---
name: Tensor Terror Zero behaviour
description: Measured habits of the strongest arena opponent (from ~65 arena games, Dec 2026) and what differs from our snake.
---
- Opens to the centre: mean distance from centre in turns 0-20 is 4.0 vs our 5.4; nearest food 4.9 vs 6.2 cells; eats ~2x as often in the first 50 turns. Greed when strictly nearest to food is the same as ours (~72%) — the gap is positioning, not greed.
- Eats at high health (mean 88 vs our 80); in 4-player games it is on average 2.3 longer than the longest enemy, we are 5.4 shorter.
- Edge: 17% of turns in 4p (ours 24%); in duels it does not avoid edges (26%).
- Not a team: Tensor copies killed each other 25 times by head-on — when three copies play, staying out of their fights pays.
- How it kills us: almost always ONE longer Tensor pinning us on the board edge (22 of 28 deaths had our head on the edge in the last 5 turns), finishing with a head-on into our only exit.
- Takes cells next to an equal-length head 19% of the time, never next to a longer one.
**How to apply:** simulator self-play does not reproduce these habits; ideas that win in sim (food_deny, contested-food bravery) failed on the arena. Prefer changes that address positioning/edges and confirm on the arena.
