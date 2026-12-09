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

from .game import State

WIN = 10_000_000
LOSS = -10_000_000


class Weights:
    # space 6 / opp_space 4 / contested_food 1.5 together: 0.81 vs 0.61 pts/game
    # (1 vs 3 stronger copies, 144 games); neutral in equal 2v2 and in duels.
    space = 6.0
    trapped = 60.0
    tail_unreachable = 120.0
    opp_space = 4.0  # 3+ snakes: cut opponents off (duel uses duel_opp_space)
    opp_trapped = 250.0
    opp_alive = 4000.0
    teammate_alive = 800.0
    length_lead = 90.0
    length_lead_cap = 3
    # 3+ snakes: 5 (20 lost ~0.1-0.2 pts/game in 4-player self-play).
    length_behind_cap = 5
    # Duel: with a cap of 5 the snake stopped eating once 6+ behind while the
    # opponent grew to twice its length (arena loss); 20 won 56% of duels.
    duel_length_behind_cap = 20
    food_hungry = 9.0
    food_normal = 3.0
    starving = 5000.0
    health = 0.6
    h2h_danger = 140.0
    h2h_threat = 35.0
    hungry_threshold = 35
    # Duel (1v1): space difference matters as much as own space; trap harder.
    duel_opp_space = 4.0
    duel_opp_trapped = 700.0
    duel_edge = 40.0  # 30-60 won 56-59% of duels vs 0; 150 lost (42%)
    duel_center = 0.0
    duel_edge_opp = 0.5  # share of the edge/center term credited for pushing the opponent out
    # Multi-snake games (3+): grow early, keep away from corners/edges.
    grow_target = 8
    food_grow = 8.0
    size = 40.0
    contested_food = 1.5
    center = 0.0  # tried 3.0: no gain in self-play
    multi_edge = 0.0  # head-on-edge penalty in 3+ snake games; 40 was neutral
    # Search: unsearched snakes default to the head-to-head that kills us (1)
    # or to a plain safe move (0); adversaries farther than this are not searched.
    default_kill = 0
    adversary_radius = 8
    # Unsearched snakes step onto adjacent food when their health is below this.
    bg_food_health = 40  # 101 (always eat) was neutral
    # 3+ snakes: flat reward per body segment up to grow_abs_cap (eating always pays,
    # even when far behind the longest opponent where length_lead is capped).
    # 30: +0.17 pts/game, 60: +0.21, 100: +0.04 (4-player self-play, 144 games each).
    grow_abs = 60.0
    grow_abs_cap = 20
    # 3+ snakes: reward per health point at the leaf. 0: it rewarded eating *late*
    # (higher leaf health), so the snake circled food; eat_now does this right.
    multi_health = 0.0
    # Cap on the food distance used by the non-hungry food terms. Without it,
    # eating makes the "distance to nearest food" jump to the next (far) food,
    # so the search kept food next to its head and circled it instead of eating.
    food_dist_cap = 99
    # The two closest adversaries within this distance move jointly (they can pinch us).
    joint_radius = 3
    # 3+ snakes: search bonus for each food we eat, eat_now * eat_decay**ply, so
    # eating now beats eating the same food later (the static evaluation alone
    # cannot tell them apart; higher leaf health even favoured eating late).
    eat_now = 150.0  # vs eat_now=0: 2v2 114-102, 1-vs-3 strong 0.79 vs 0.65 pts/game
    eat_decay = 0.7


_MASKS: dict = {}


def _masks(width: int, height: int):
    key = (width, height)
    m = _MASKS.get(key)
    if m is None:
        n = width * height
        full = (1 << n) - 1
        not_left = 0   # cells with x > 0 (may shift right->left source)
        not_right = 0  # cells with x < width - 1
        for c in range(n):
            x = c % width
            if x > 0:
                not_left |= 1 << c
            if x < width - 1:
                not_right |= 1 << c
        m = (full, not_left, not_right)
        _MASKS[key] = m
    return m


def territory(state: State, mk: int):
    """Bitboard version of the simultaneous BFS ("Voronoi") from every head.

    Returns (counts, owned_masks, my_food_dist) where my_food_dist is the BFS
    distance from snake `mk` to the nearest food in its own area (or None).

    * Body cells are walls only until that segment slides away. (Assuming that
      snakes next to food grow was tried and lost games in the simulator.)
    * Cells reached by two snakes on the same turn go to the longer one;
      equal lengths make the cell contested (nobody's, not expanded).
    * Stalling: a snake whose area has at least `d` cells could have killed
      time inside it, so at turn `d` it may expand from its whole area (this
      lets a coiled snake reach its tail and freshly freed body cells).
    """
    width = state.width
    full, not_left, not_right = _masks(width, state.height)
    snakes = state.snakes
    food = state.food

    free_at: dict = {}
    heads = 0
    for s in snakes:
        body = s.body
        t = len(body)
        heads |= 1 << body[0]
        for c in body:
            if t > free_at.get(c, 0):
                free_at[c] = t
            t -= 1
    release: dict = {}
    blocked = 0
    for c, t in free_at.items():
        bit = 1 << c
        release[t] = release.get(t, 0) | bit
        blocked |= bit
    last_release = max(release) if release else 0

    food_mask = 0
    for f in food:
        food_mask |= 1 << f

    order = sorted(range(len(snakes)), key=lambda k: -len(snakes[k].body))
    lengths = [len(s.body) for s in snakes]
    owned = [1 << s.body[0] for s in snakes]
    frontier = owned[:]
    counts = [1] * len(snakes)
    visited = heads
    my_food = None
    d = 0
    while True:
        d += 1
        freed = release.get(d)
        if freed:
            blocked &= ~freed
        avail = full & ~visited & ~blocked
        any_new = False
        taken = 0
        i = 0
        nk = len(order)
        new = [0] * len(snakes)
        while i < nk:
            j = i
            ln = lengths[order[i]]
            while j < nk and lengths[order[j]] == ln:
                j += 1
            seen = 0
            dup = 0
            for k in order[i:j]:
                src = frontier[k]
                if counts[k] >= d:
                    src |= owned[k]
                if not src:
                    continue
                e = ((src & not_right) << 1) | ((src & not_left) >> 1) | (src << width) | (src >> width)
                g = e & avail & ~taken
                new[k] = g
                dup |= seen & g
                seen |= g
            if dup:
                for k in order[i:j]:
                    new[k] &= ~dup
            taken |= seen
            i = j
        if taken:
            any_new = True
            visited |= taken
        for k in range(len(snakes)):
            g = new[k]
            frontier[k] = g
            if g:
                owned[k] |= g
                counts[k] += g.bit_count()
        if my_food is None and new[mk] & food_mask:
            my_food = d
        if not any_new and d >= last_release:
            break
    return counts, owned, my_food


def evaluate(state: State, me_id: str, teammates: frozenset, w=Weights) -> float:
    snakes = state.snakes
    mk = -1
    for k, s in enumerate(snakes):
        if s.id == me_id:
            mk = k
            break
    me = snakes[mk]
    my_len = len(me.body)

    counts, owned, food_dist = territory(state, mk)
    score = 0.0

    # --- space -------------------------------------------------------------
    my_space = counts[mk]
    score += my_space * w.space
    if my_space < my_len:
        score -= (my_len - my_space) * w.trapped
    tail = me.body[-1]
    if not (owned[mk] >> tail) & 1 and my_space < my_len * 2:
        score -= w.tail_unreachable

    # --- opponents -----------------------------------------------------------
    duel = len(snakes) == 2 and snakes[1 - mk].id not in teammates
    opp_space_w = w.duel_opp_space if duel else w.opp_space
    opp_trapped_w = w.duel_opp_trapped if duel else w.opp_trapped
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
        score -= counts[k] * opp_space_w
        if counts[k] < olen:
            score += opp_trapped_w * min(1.0, (olen - counts[k]) / max(1, olen))
        if olen > max_opp_len:
            max_opp_len = olen
        oh = s.body[0]
        manhattan = abs(oh % width - hx) + abs(oh // width - hy)
        if manhattan == 2:
            if olen >= my_len:
                score -= w.h2h_danger
            else:
                score += w.h2h_threat

    # --- duel: stay off the walls ------------------------------------------------
    # A longer opponent running parallel one row inside seals a snake against
    # the wall; the cut-off is deeper than our search sees (arena losses).
    if duel and (w.duel_edge or w.duel_center):
        hgt = state.height
        on_edge = hx == 0 or hy == 0 or hx == width - 1 or hy == hgt - 1
        if on_edge:
            score -= w.duel_edge
        if w.duel_center:
            cx, cy = (width - 1) / 2, (hgt - 1) / 2
            score -= (abs(hx - cx) + abs(hy - cy)) * w.duel_center
        for k, s in enumerate(snakes):
            if k != mk:
                ox, oy = s.body[0] % width, s.body[0] // width
                if ox == 0 or oy == 0 or ox == width - 1 or oy == hgt - 1:
                    score += w.duel_edge * w.duel_edge_opp
                if w.duel_center:
                    score += (abs(ox - cx) + abs(oy - cy)) * w.duel_center * w.duel_edge_opp

    # --- length --------------------------------------------------------------
    lead = my_len - max_opp_len if max_opp_len else w.length_lead_cap
    behind_cap = w.duel_length_behind_cap if duel else w.length_behind_cap
    lead = max(-behind_cap, min(w.length_lead_cap, lead))
    score += lead * w.length_lead

    # --- food / health ---------------------------------------------------------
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
            score -= min(food_dist, w.food_dist_cap) * w.food_normal
    score += health * w.health if health < w.hungry_threshold else w.hungry_threshold * w.health

    # --- multi-snake: grow early and hold the middle -----------------------------
    if not duel and len(snakes) > 2:
        if w.grow_abs:
            score += min(my_len, w.grow_abs_cap) * w.grow_abs
        score += health * w.multi_health
        short = w.grow_target - my_len
        if short > 0:
            score -= short * w.size
            if food_dist is not None:
                score -= min(food_dist, w.food_dist_cap) * w.food_grow
            elif state.food:
                # No food in our own area: still drift towards the nearest one
                # instead of idling in a corner.
                near = min(abs(f % width - hx) + abs(f // width - hy) for f in state.food)
                score -= min(near, w.food_dist_cap) * w.food_grow * w.contested_food
        if w.multi_edge and (hx == 0 or hy == 0 or hx == width - 1 or hy == state.height - 1):
            score -= w.multi_edge
        if w.center:
            cx, cy = (width - 1) / 2, (state.height - 1) / 2
            score -= (abs(hx - cx) + abs(hy - cy)) * w.center

    return score
