"""Simple reference opponents used by the local simulator."""
from __future__ import annotations

import random
from collections import deque

from .game import State, blocked_cells, neighbor_table, parse, safe_moves


def _flood(state: State, start: int, blocked: set, limit: int) -> int:
    nbrs = neighbor_table(state.width, state.height)
    seen = {start}
    q = deque([start])
    while q and len(seen) < limit:
        c = q.popleft()
        for _, nc in nbrs[c]:
            if nc not in seen and nc not in blocked:
                seen.add(nc)
                q.append(nc)
    return len(seen)


def greedy_move(game_state: dict) -> dict:
    """Typical intermediate snake: flood fill safety, head-to-head avoidance, food seeking."""
    state, me_id = parse(game_state)
    me = state.get(me_id)
    blocked = blocked_cells(state)
    nbrs = neighbor_table(state.width, state.height)
    danger = set()
    prey = set()
    for s in state.snakes:
        if s.id == me_id:
            continue
        for _, c in nbrs[s.head]:
            (danger if s.length >= me.length else prey).add(c)

    best, best_score = None, None
    for d, c in safe_moves(state, me, blocked):
        space = _flood(state, c, blocked, me.length * 2 + 2)
        score = 0.0
        if space < me.length:
            score -= 1000 + (me.length - space) * 10
        if c in danger:
            score -= 500
        if c in prey:
            score += 30
        if state.food:
            fd = min(state.manhattan(c, f) for f in state.food)
            score -= fd * (3 if me.health < 50 else 1)
        if best_score is None or score > best_score:
            best, best_score = d, score
    if best is None:
        best = nbrs[me.head][0][0]
    return {"move": best}


def random_safe_move(game_state: dict) -> dict:
    state, me_id = parse(game_state)
    me = state.get(me_id)
    options = [d for d, _ in safe_moves(state, me, blocked_cells(state))]
    return {"move": random.choice(options) if options else "up"}
