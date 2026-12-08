"""Entry point for move decisions: turns an API request into a move."""
from __future__ import annotations

import os
import time

from .game import parse
from .search import Searcher

# Network round trip + Flask overhead we keep in reserve (milliseconds).
LATENCY_MARGIN_MS = int(os.environ.get("LATENCY_MARGIN_MS", "170"))
MAX_THINK_MS = int(os.environ.get("MAX_THINK_MS", "330"))
MIN_THINK_MS = 40


def think_budget_ms(game_state: dict) -> int:
    timeout = int(game_state.get("game", {}).get("timeout", 500) or 500)
    return max(MIN_THINK_MS, min(MAX_THINK_MS, timeout - LATENCY_MARGIN_MS))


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


def choose_move(game_state: dict, budget_ms: int | None = None, verbose: bool = True) -> dict:
    started = time.perf_counter()
    if budget_ms is None:
        budget_ms = think_budget_ms(game_state)
    state, me_id = parse(game_state)
    searcher = Searcher(
        state,
        me_id,
        deadline=started + budget_ms / 1000.0,
        teammates=teammates_of(game_state),
    )
    move = searcher.best_move()
    if verbose:
        elapsed = (time.perf_counter() - started) * 1000
        scores = ", ".join(f"{m}={v:.0f}" for m, v in searcher.root_scores.items())
        print(
            f"MOVE turn={game_state.get('turn')} -> {move} | depth={searcher.depth_reached} "
            f"nodes={searcher.nodes} {elapsed:.0f}ms | {scores}",
            flush=True,
        )
    return {"move": move}
