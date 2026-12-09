"""Local Battlesnake simulator (Standard rules, 11x11).

Runs many games between bots using the same JSON API our server receives and
scores them like the tournament: 1st place = 2 points, 2nd = 1, others = 0.

Examples:
    python simulate.py --snakes ours,ours,greedy,greedy --games 40
    python simulate.py --snakes ours,greedy --games 40          # duels
    python simulate.py --snakes ours,ours --games 20 --budget-ms 100
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import random
import time
from collections import defaultdict

from snake.bots import greedy_move, random_safe_move
from snake.brain import choose_move
from snake.evaluate import Weights
from snake.game import MAX_HEALTH, Snake, State, step

POINTS = {1: 2, 2: 1}
CORNERS = [(1, 1), (1, 9), (9, 1), (9, 9)]
CARDINALS = [(1, 5), (5, 1), (5, 9), (9, 5)]


def make_bot(kind: str, budget_ms: int):
    # Per-bot thinking time: "<bot>@<ms>", e.g. pkg:snake_v1@160 (a stronger sparring partner).
    if "@" in kind:
        kind, ms = kind.rsplit("@", 1)
        budget_ms = int(ms)
    if kind == "ours":
        return lambda gs: choose_move(gs, budget_ms=budget_ms, verbose=False)
    if kind.startswith("ours:"):
        # Weight variant, e.g. ours:space=5;opp_space=2 (see snake/evaluate.py Weights)
        overrides = {k: float(v) for k, v in (kv.split("=") for kv in kind[5:].split(";"))}
        weights = type("TunedWeights", (Weights,), overrides)
        return lambda gs: choose_move(gs, budget_ms=budget_ms, verbose=False, weights=weights)
    if kind == "greedy":
        return greedy_move
    if kind == "random":
        return random_safe_move
    if kind.startswith("pkg:"):
        # Another version of our snake, e.g. a saved copy: --extra-path /tmp/v1 --snakes ours,pkg:snake_v1
        import importlib
        brain = importlib.import_module(kind[4:] + ".brain")
        return lambda gs: brain.choose_move(gs, budget_ms=budget_ms, verbose=False)
    raise ValueError(f"unknown bot {kind}")


def initial_state(n: int, rng: random.Random, width: int = 11, height: int = 11) -> State:
    spots = CORNERS[:] if rng.random() < 0.5 else CARDINALS[:]
    if n > 4:
        spots = CORNERS + CARDINALS
    rng.shuffle(spots)
    snakes, food = [], set()
    cx, cy = width // 2, height // 2
    for i in range(n):
        x, y = spots[i]
        cell = y * width + x
        snakes.append(Snake(f"s{i}", [cell] * 3, MAX_HEALTH, name=f"s{i}"))
        # One food diagonally next to each snake, towards the centre where possible.
        options = [(x + dx, y + dy) for dx in (-1, 1) for dy in (-1, 1)]
        options = [(fx, fy) for fx, fy in options if 0 <= fx < width and 0 <= fy < height
                   and abs(fx - cx) + abs(fy - cy) < abs(x - cx) + abs(y - cy) + 2
                   and (fx, fy) != (cx, cy)]
        if options:
            fx, fy = rng.choice(options)
            food.add(fy * width + fx)
    food.add(cy * width + cx)
    return State(width, height, snakes, food, 0)


def to_json(state: State, game_id: str, you: Snake) -> dict:
    w = state.width

    def pt(c):
        return {"x": c % w, "y": c // w}

    def sn(s: Snake):
        return {
            "id": s.id, "name": s.name, "health": s.health,
            "body": [pt(c) for c in s.body], "head": pt(s.body[0]),
            "length": len(s.body), "latency": "0", "shout": "", "squad": s.squad,
            "customizations": {},
        }

    return {
        "game": {"id": game_id, "ruleset": {"name": "standard"}, "map": "standard", "timeout": 500, "source": "sim"},
        "turn": state.turn,
        "board": {
            "width": w, "height": state.height,
            "food": [pt(c) for c in state.food], "hazards": [],
            "snakes": [sn(s) for s in state.snakes],
        },
        "you": sn(you),
    }


def play_game(args) -> dict:
    kinds, seed, budget_ms, max_turns = args
    rng = random.Random(seed)
    random.seed(seed)
    bots = [make_bot(k, budget_ms) for k in kinds]
    state = initial_state(len(kinds), rng)
    death_turn = {}
    max_move_ms = defaultdict(float)
    while len(state.snakes) > 1 and state.turn < max_turns:
        moves = {}
        for s in state.snakes:
            idx = int(s.id[1:])
            t0 = time.perf_counter()
            moves[s.id] = bots[idx](to_json(state, f"g{seed}", s))["move"]
            max_move_ms[idx] = max(max_move_ms[idx], (time.perf_counter() - t0) * 1000)
        before = {s.id for s in state.snakes}
        state = step(state, moves, rng)
        after = {s.id for s in state.snakes}
        for sid in before - after:
            death_turn[sid] = state.turn
    for s in state.snakes:
        death_turn[s.id] = 10 ** 6  # survivor

    # Rank: later death is better; simultaneous deaths share the average points.
    order = sorted(death_turn.items(), key=lambda kv: -kv[1])
    points = {}
    rank = 1
    i = 0
    while i < len(order):
        j = i
        while j < len(order) and order[j][1] == order[i][1]:
            j += 1
        group = order[i:j]
        pts = sum(POINTS.get(r, 0) for r in range(rank, rank + len(group))) / len(group)
        for sid, _ in group:
            points[int(sid[1:])] = (pts, rank)
        rank += len(group)
        i = j
    return {"points": points, "turns": state.turn, "max_ms": dict(max_move_ms)}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--snakes", default="ours,ours,greedy,greedy",
                   help="comma separated bots per slot: ours, ours:<w>=<v>;..., greedy, random, pkg:<package>")
    p.add_argument("--games", type=int, default=20)
    p.add_argument("--budget-ms", type=int, default=60, help="thinking time for 'ours' per move")
    p.add_argument("--max-turns", type=int, default=600)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--extra-path", default="", help="directory added to sys.path for pkg: bots")
    p.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 1))
    a = p.parse_args()

    if a.extra_path:
        import os
        import sys
        for extra in reversed(a.extra_path.split(os.pathsep)):
            sys.path.insert(0, extra)
        os.environ["PYTHONPATH"] = a.extra_path + os.pathsep + os.environ.get("PYTHONPATH", "")
    kinds = a.snakes.split(",")
    jobs = [(kinds, a.seed + g, a.budget_ms, a.max_turns) for g in range(a.games)]
    started = time.time()
    with mp.Pool(a.workers) as pool:
        results = pool.map(play_game, jobs)

    by_kind_pts = defaultdict(float)
    by_kind_slots = defaultdict(int)
    by_kind_first = defaultdict(int)
    max_ms = defaultdict(float)
    for r in results:
        for idx, (pts, rank) in r["points"].items():
            k = kinds[idx]
            by_kind_pts[k] += pts
            by_kind_slots[k] += 1
            if rank == 1:
                by_kind_first[k] += 1
        for idx, ms in r["max_ms"].items():
            max_ms[kinds[idx]] = max(max_ms[kinds[idx]], ms)

    print(f"{a.games} games, {a.snakes}, avg turns {sum(r['turns'] for r in results) / len(results):.0f}, "
          f"{time.time() - started:.0f}s")
    for k in by_kind_slots:
        n = by_kind_slots[k]
        print(f"  {k:7s} avg points/game {by_kind_pts[k] / n:.2f}   1st place {by_kind_first[k] / n:.0%}   "
              f"team points {by_kind_pts[k]:.0f}   slowest move {max_ms[k]:.0f}ms")


if __name__ == "__main__":
    main()
