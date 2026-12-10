"""ctypes bridge to the C search engine (engine.c).

The C code is a line-by-line port of search.py/evaluate.py/game.step, so it
plays exactly like the Python search, only much faster (deeper search).
The shared library is compiled on first use when missing or out of date;
if that fails, `available()` is False and brain.py uses the Python search.

The C code keeps its search state in globals, so every thread loads its own
copy of the library (dlopen of a distinct file gives separate globals).
"""
from __future__ import annotations

import ctypes
import os
import itertools
import shutil
import subprocess
import sys
import tempfile
import threading

from .game import DIRECTIONS, State

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(_HERE, "engine.c")
_LIB = os.path.join(_HERE, "_engine.so")

# Order must match the W_* enum in engine.c.
WEIGHT_NAMES = (
    "space", "trapped", "tail_unreachable", "opp_space", "opp_trapped", "opp_alive",
    "teammate_alive", "length_lead", "length_lead_cap", "length_behind_cap",
    "duel_length_behind_cap", "food_hungry", "food_normal", "starving", "health",
    "h2h_danger", "h2h_threat", "hungry_threshold", "duel_opp_space", "duel_opp_trapped",
    "duel_edge", "duel_edge_opp", "grow_target", "food_grow", "size",
    "contested_food", "adversary_radius",
    "bg_food_health", "grow_abs", "grow_abs_cap", "joint_radius", "eat_now", "eat_decay",
    "food_deny", "food_deny_cap", "no_trade", "squeeze", "center_pull", "edge_multi", "center_nofood", "self_squeeze", "food_always", "tt",
)

MAX_CELLS = 128
MAX_SNAKES = 8
MAX_BODY = 100  # leaves room for growth inside the search (C buffer is 132)

_error = None
_built = False
_build_lock = threading.Lock()
_local = threading.local()
_copy_seq = itertools.count()
_COPY_DIR = os.path.join(tempfile.gettempdir(), "battlesnake-engine")


def _build() -> None:
    if os.path.exists(_LIB) and os.path.getmtime(_LIB) >= os.path.getmtime(_SRC):
        return
    tmp = f"{_LIB}.{os.getpid()}.tmp"
    subprocess.run(
        ["cc", "-O2", "-shared", "-fPIC", "-o", tmp, _SRC, "-lm"],
        check=True, capture_output=True, timeout=120,
    )
    os.replace(tmp, _LIB)


def _declare(lib) -> None:
    ip = ctypes.POINTER(ctypes.c_int)
    dp = ctypes.POINTER(ctypes.c_double)
    lib.choose.restype = ctypes.c_int
    lib.choose.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ip, ip, ip, ip, ctypes.c_int, ip,
        ctypes.c_int, ctypes.c_uint, dp, ctypes.c_double, ctypes.c_int, ctypes.c_int,
        ip, ctypes.POINTER(ctypes.c_long), dp,
    ]
    lib.eval_only.restype = ctypes.c_double
    lib.eval_only.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ip, ip, ip, ip, ctypes.c_int, ip,
        ctypes.c_int, ctypes.c_uint, dp,
    ]


def _load():
    """This thread's copy of the library, or None if the engine is unavailable."""
    global _error, _built
    lib = getattr(_local, "lib", None)
    if lib is not None or _error is not None:
        return lib
    try:
        with _build_lock:
            if not _built:
                try:
                    _build()
                except Exception as e:  # no compiler: use a prebuilt library if present
                    if not os.path.exists(_LIB):
                        raise
                    print(f"cengine: rebuild failed ({e}); using existing library", file=sys.stderr)
                _built = True
        os.makedirs(_COPY_DIR, exist_ok=True)
        tag = abs(hash(_LIB)) % 10**8  # distinct per package copy (simulator runs several)
        # Unique name per load: thread idents are reused after a thread exits, and
        # overwriting a library that is still mapped crashes the process.
        copy = os.path.join(_COPY_DIR, f"engine_{tag}_{os.getpid()}_{next(_copy_seq)}.so")
        shutil.copyfile(_LIB, copy)
        lib = ctypes.CDLL(copy)
        os.remove(copy)  # stays mapped; avoids piling up one file per request thread
        _declare(lib)
        _local.lib = lib
    except Exception as e:
        _error = e
        print(f"cengine: unavailable, using Python search ({e})", file=sys.stderr)
    return lib


def available() -> bool:
    return _load() is not None


def supports(state: State) -> bool:
    return (
        state.width * state.height <= MAX_CELLS
        and len(state.snakes) <= MAX_SNAKES
        and all(len(s.body) <= MAX_BODY for s in state.snakes)
    )


def _pack(state: State, me_id: str, teammates: frozenset, weights):
    n = len(state.snakes)
    ids = (ctypes.c_int * n)(*range(n))
    lens = (ctypes.c_int * n)(*(len(s.body) for s in state.snakes))
    flat = [c for s in state.snakes for c in s.body]
    bodies = (ctypes.c_int * max(1, len(flat)))(*flat)
    healths = (ctypes.c_int * n)(*(s.health for s in state.snakes))
    food = sorted(state.food)
    food_arr = (ctypes.c_int * max(1, len(food)))(*food)
    me = next(k for k, s in enumerate(state.snakes) if s.id == me_id)
    team = 0
    for k, s in enumerate(state.snakes):
        if s.id in teammates:
            team |= 1 << k
    wv = (ctypes.c_double * len(WEIGHT_NAMES))(*(float(getattr(weights, name)) for name in WEIGHT_NAMES))
    return (state.width, state.height, n, ids, lens, bodies, healths, len(food), food_arr, me, team, wv)


def search(state: State, me_id: str, teammates: frozenset, weights, budget_s: float,
           max_depth: int = 30, max_adversaries: int = 3):
    """Returns (move, depth_reached, nodes, {move: score})."""
    lib = _load()
    args = _pack(state, me_id, teammates, weights)
    depth = ctypes.c_int(0)
    nodes = ctypes.c_long(0)
    scores = (ctypes.c_double * 4)()
    mv = lib.choose(*args, ctypes.c_double(budget_s), max_depth, max_adversaries,
                    ctypes.byref(depth), ctypes.byref(nodes), scores)
    if mv < 0:
        raise MemoryError("engine could not allocate its tables")
    root = {DIRECTIONS[i]: scores[i] for i in range(4) if scores[i] == scores[i]}
    return DIRECTIONS[mv], depth.value, nodes.value, root


def evaluate(state: State, me_id: str, teammates: frozenset, weights) -> float:
    return _load().eval_only(*_pack(state, me_id, teammates, weights))
