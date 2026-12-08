"""Adaptive think-time budget.

The game engine reports, for every snake, the latency it measured for that
snake's previous /move response (`you.latency`). That number is our own
compute time plus network + proxy overhead. We remember how long we computed
last turn, so `latency - compute` is the overhead we actually paid. Keeping a
short history of those samples lets us shrink the think time when the network
is slow/spiky and grow it when it is fast, so the total response time stays
stable and well under the timeout.

History is kept in small files under a temp dir so it is shared between
gunicorn worker processes (consecutive turns of one game may hit different
workers).
"""
from __future__ import annotations

import json
import os
import tempfile

TARGET_LATENCY_MS = int(os.environ.get("TARGET_LATENCY_MS", "380"))
SAFETY_MS = int(os.environ.get("SAFETY_MS", "70"))
MAX_THINK_MS = int(os.environ.get("MAX_THINK_MS", "260"))
MIN_THINK_MS = int(os.environ.get("MIN_THINK_MS", "30"))
DEFAULT_OVERHEAD_MS = int(os.environ.get("DEFAULT_OVERHEAD_MS", "200"))
HISTORY = 8

_DIR = os.path.join(tempfile.gettempdir(), "battlesnake-timing")


def _path(game_state: dict) -> str | None:
    try:
        key = f"{game_state['game']['id']}_{game_state['you']['id']}"
    except Exception:
        return None
    safe = "".join(c for c in key if c.isalnum() or c in "-_")
    return os.path.join(_DIR, safe + ".json")


def _load(path: str | None) -> dict:
    if not path:
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def _save(path: str | None, data: dict) -> None:
    if not path:
        return
    try:
        os.makedirs(_DIR, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except Exception:
        pass


def _reported_latency(game_state: dict) -> int | None:
    try:
        return int(float(game_state["you"].get("latency") or 0))
    except Exception:
        return None


def plan_budget(game_state: dict) -> tuple[int, dict]:
    """Return (think budget ms, info for logging) and record the overhead sample."""
    timeout = int(game_state.get("game", {}).get("timeout", 500) or 500)
    path = _path(game_state)
    data = _load(path)
    samples = list(data.get("overheads", []))

    latency = _reported_latency(game_state)
    last_compute = data.get("last_compute")
    turn = game_state.get("turn", 0)
    if last_compute is not None and data.get("last_turn") == turn - 1 and latency is not None:
        if latency <= 0 or latency >= timeout:
            # Timed out (or unknown) last turn: assume the worst.
            samples.append(timeout)
        else:
            samples.append(max(0, latency - last_compute))
        samples = samples[-HISTORY:]
    data["overheads"] = samples

    if samples:
        ordered = sorted(samples)
        typical = ordered[len(ordered) // 2]
        # Second-largest recent sample: reacts to spikes without one outlier
        # crushing the budget for many turns.
        high = ordered[-2] if len(ordered) >= 3 else ordered[-1]
    else:
        typical = high = DEFAULT_OVERHEAD_MS

    budget = min(
        MAX_THINK_MS,
        TARGET_LATENCY_MS - typical,  # keep total latency steady
        timeout - SAFETY_MS - high,  # never risk the timeout
    )
    budget = max(MIN_THINK_MS, budget)
    _save(path, data)
    return budget, {"overhead": typical, "overhead_hi": high, "latency": latency}


def record_compute(game_state: dict, compute_ms: float) -> None:
    path = _path(game_state)
    data = _load(path)
    data["last_compute"] = int(compute_ms)
    data["last_turn"] = game_state.get("turn", 0)
    _save(path, data)


def forget(game_state: dict) -> None:
    path = _path(game_state)
    if path:
        try:
            os.remove(path)
        except Exception:
            pass
