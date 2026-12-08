"""Static evaluation of a position from one snake's point of view.

Main ideas (from the strategy research):
* Space control: a simultaneous BFS from every head (Voronoi) tells which
  cells each snake reaches first. Body segments count as walls only until
  they slide away, so the tail is treated as a future free cell
  (the "chase your tail" rule).
* Never enter a region smaller than your own length (pocket/trap check).
* Eat when hungry or when not clearly the longest snake (head-to-head wins
  go to the longer snake).
* Avoid squares where a longer or equal snake can meet our head next turn,
  and threaten shorter snakes the same way.
"""
from __future__ import annotations

from .game import State, neighbor_table

WIN = 10_000_000
LOSS = -10_000_000


class Weights:
    space = 4.0
    trapped = 60.0
    tail_unreachable = 120.0
    opp_space = 1.5
    opp_trapped = 250.0
    opp_alive = 4000.0
    teammate_alive = 800.0
    length_lead = 90.0
    length_lead_cap = 3
    length_behind_cap = 5
    food_hungry = 9.0
    food_normal = 3.0
    starving = 5000.0
    health = 0.6
    h2h_danger = 140.0
    h2h_threat = 35.0
    hungry_threshold = 35


def voronoi(state: State):
    """Return (owner, dist, counts) of a simultaneous BFS from every head.

    owner[c] = index of the snake that reaches c first (-2 contested, -1 none).
    """
    width, height = state.width, state.height
    n = width * height
    nbrs = neighbor_table(width, height)
    snakes = state.snakes

    free_at = [0] * n
    for s in snakes:
        body = s.body
        length = len(body)
        for i, c in enumerate(body):
            t = length - i
            if t > free_at[c]:
                free_at[c] = t

    owner = [-1] * n
    dist = [-1] * n
    lengths = [len(s.body) for s in snakes]
    counts = [0] * len(snakes)
    frontier = []
    for k, s in enumerate(snakes):
        h = s.body[0]
        if dist[h] == 0:  # two heads on one cell cannot happen after step
            owner[h] = -2
            continue
        owner[h] = k
        dist[h] = 0
        frontier.append(h)

    d = 0
    while frontier:
        d += 1
        claims = {}
        for c in frontier:
            k = owner[c]
            if k < 0:
                continue
            for _, nc in nbrs[c]:
                if dist[nc] != -1 or free_at[nc] > d:
                    continue
                prev = claims.get(nc)
                if prev is None:
                    claims[nc] = k
                elif prev >= 0 and prev != k:
                    if lengths[k] > lengths[prev]:
                        claims[nc] = k
                    elif lengths[k] == lengths[prev]:
                        claims[nc] = -2
        frontier = []
        for nc, k in claims.items():
            dist[nc] = d
            owner[nc] = k
            if k >= 0:
                counts[k] += 1
            frontier.append(nc)
    return owner, dist, counts


def evaluate(state: State, me_id: str, teammates: frozenset, w=Weights) -> float:
    snakes = state.snakes
    mk = -1
    for k, s in enumerate(snakes):
        if s.id == me_id:
            mk = k
            break
    me = snakes[mk]
    my_len = len(me.body)

    owner, dist, counts = voronoi(state)
    score = 0.0

    # --- space -------------------------------------------------------------
    my_space = counts[mk]
    score += my_space * w.space
    if my_space < my_len:
        score -= (my_len - my_space) * w.trapped
    tail = me.body[-1]
    if owner[tail] != mk and my_space < my_len * 2:
        score -= w.tail_unreachable

    # --- opponents -----------------------------------------------------------
    max_opp_len = 0
    my_head = me.body[0]
    width = state.width
    hx, hy = my_head % width, my_head // width
    for k, s in enumerate(snakes):
        if k == mk:
            continue
        if s.id in teammates:
            score += w.teammate_alive
            continue
        olen = len(s.body)
        score -= w.opp_alive
        score -= counts[k] * w.opp_space
        if counts[k] < olen:
            score += w.opp_trapped * min(1.0, (olen - counts[k]) / max(1, olen))
        if olen > max_opp_len:
            max_opp_len = olen
        oh = s.body[0]
        manhattan = abs(oh % width - hx) + abs(oh // width - hy)
        if manhattan == 2:
            if olen >= my_len:
                score -= w.h2h_danger
            else:
                score += w.h2h_threat

    # --- length --------------------------------------------------------------
    lead = my_len - max_opp_len if max_opp_len else w.length_lead_cap
    lead = max(-w.length_behind_cap, min(w.length_lead_cap, lead))
    score += lead * w.length_lead

    # --- food / health ---------------------------------------------------------
    food_dist = None
    for f in state.food:
        if owner[f] == mk:
            fd = dist[f]
            if food_dist is None or fd < food_dist:
                food_dist = fd
    health = me.health
    if food_dist is None:
        if health < 20:
            score -= w.starving * (20 - health) / 20
    else:
        if food_dist > health:
            score -= w.starving
        hungry = health < w.hungry_threshold
        if hungry:
            score -= food_dist * w.food_hungry
        elif max_opp_len and my_len - max_opp_len < 2:
            score -= food_dist * w.food_normal
    score += health * w.health if health < w.hungry_threshold else w.hungry_threshold * w.health

    return score
