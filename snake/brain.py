"""Entry point for move decisions: turns an API request into a move."""
from __future__ import annotations

import os
import time
import traceback

from .evaluate import Weights
from .game import parse
from .search import Searcher

from . import cengine, timing

# The C engine plays exactly like the Python search, only ~100x faster.
USE_C = os.environ.get("SNAKE_ENGINE", "c") != "py"


def teammates_of(game_state: dict) -> frozenset:
    """Snakes in our squad (only filled in squad-style games; otherwise empty)."""
    my_squad = game_state["you"].get("squad") or ""
    if not my_squad:
        return frozenset()
    return frozenset(
        s["id"]
        for s in game_state["board"]["snakes"]
        if s["id"] != game_state["you"]["id"] and (s.get("squad") or "") == my_squad
    )


def fallback_move(game_state: dict) -> str:
    """Last-resort move computed straight from the raw JSON: stay on the board,
    avoid bodies, prefer squares with more free neighbours."""
    try:
        board = game_state["board"]
        w, h = board["width"], board["height"]
        head = game_state["you"]["body"][0]
        occupied = {(p["x"], p["y"]) for s in board.get("snakes", []) for p in s.get("body", [])[:-1]}
        deltas = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}

        def free(x, y):
            return 0 <= x < w and 0 <= y < h and (x, y) not in occupied

        best, best_score = "up", -1
        for d, (dx, dy) in deltas.items():
            x, y = head["x"] + dx, head["y"] + dy
            if not free(x, y):
                continue
            score = sum(free(x + ax, y + ay) for ax, ay in deltas.values())
            if score > best_score:
                best, best_score = d, score
        return best
    except Exception:
        return "up"


TIE_EPS = 0.5
_DELTAS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}


def break_tie(state, me_id: str, move: str, root_scores: dict) -> str:
    """Among moves whose score equals the best one, prefer the nearest food, then the centre."""
    if len(root_scores) < 2 or move not in root_scores:
        return move
    best = root_scores[move]
    tied = [m for m, v in root_scores.items() if v >= best - TIE_EPS]
    if len(tied) < 2:
        return move
    w = state.width
    head = state.get(me_id).head
    hx, hy = head % w, head // w
    cx, cy = (w - 1) / 2, (state.height - 1) / 2
    food = [(f % w, f // w) for f in state.food]

    def key(m):
        dx, dy = _DELTAS[m]
        x, y = hx + dx, hy + dy
        fd = min((abs(x - fx) + abs(y - fy) for fx, fy in food), default=0)
        return (fd, abs(x - cx) + abs(y - cy), m != move)

    return min(tied, key=key)


def choose_move(game_state: dict, budget_ms: int | None = None, verbose: bool = True, weights=None) -> dict:
    try:
        return _choose_move(game_state, budget_ms, verbose, weights)
    except Exception:
        traceback.print_exc()
        move = fallback_move(game_state)
        print(f"MOVE turn={game_state.get('turn')} -> {move} (FALLBACK after error)", flush=True)
        return {"move": move}


def _choose_move(game_state: dict, budget_ms: int | None, verbose: bool, weights=None) -> dict:
    started = time.perf_counter()
    adaptive = budget_ms is None
    net = {}
    if adaptive:
        budget_ms, net = timing.plan_budget(game_state)
    state, me_id = parse(game_state)
    deadline = started + budget_ms / 1000.0
    teammates = teammates_of(game_state)
    weights = weights or Weights
    if weights.center_pull and state.turn >= weights.center_turns:
        weights = type("LateWeights", (weights,), {"center_pull": 0.0})
    engine = "py"
    move = None
    if USE_C and cengine.supports(state) and cengine.available():
        try:
            move, depth, nodes, root_scores = cengine.search(
                state, me_id, teammates, weights, max(0.001, deadline - time.perf_counter()),
                max_adversaries=int(weights.max_adversaries),
            )
            engine = "c"
        except Exception:
            traceback.print_exc()
            move = None
    if move is None:
        searcher = Searcher(state, me_id, deadline=deadline, teammates=teammates, weights=weights,
                            max_adversaries=int(weights.max_adversaries))
        move = searcher.best_move()
        depth, nodes, root_scores = searcher.depth_reached, searcher.nodes, searcher.root_scores
    if weights.tie_food and len(state.snakes) > 2:
        move = break_tie(state, me_id, move, root_scores)
    elapsed = (time.perf_counter() - started) * 1000
    if adaptive:
        timing.record_compute(game_state, elapsed)
    if verbose:
        scores = ", ".join(f"{m}={v:.0f}" for m, v in root_scores.items())
        print(
            f"MOVE turn={game_state.get('turn')} -> {move} | {engine} depth={depth} "
            f"nodes={nodes} {elapsed:.0f}ms/{budget_ms} "
            f"lat={net.get('latency')} net={net.get('overhead')}/{net.get('overhead_hi')} | {scores}",
            flush=True,
        )
    return {"move": move}


# Build/load the C engine at import (server start), not during the first move.
if USE_C:
    cengine.available()
