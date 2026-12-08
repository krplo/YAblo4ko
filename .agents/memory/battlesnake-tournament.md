---
name: Battlesnake tournament format
description: Tournament rules the user gave; drives strategy priorities (placement, duels, teammates)
---
User's tournament (stated 2026-12-08): 4 rounds of 4-snake Standard 11x11 games, 2 teams x 2 snakes, teammates change every game.
Points: 1st = 2, 2nd = 1, 3rd/4th = 0, counted for both player and team. Top 8 go to 1v1 playoffs (QF, SF single duel; final Bo5).
Team cup = most team points; tie broken by team of the individual champion.

**Why:** survival order (placement) matters more than kills in 4-player games; duel strength decides playoffs.
**How to apply:** tune evaluation for outlasting others in 4-player and winning 1v1; teammates are not identifiable in plain Standard unless `squad` is set.

## Hosting latency (measured 2026-12-09)
- Replit deployment adds ~110 ms baseline with frequent +200–250 ms spikes (seen even on GET /), so fixed 250 ms think time risked 500 ms timeouts.
- **Why:** network/proxy jitter, not our compute. **How to apply:** keep the adaptive budget driven by `you.latency`; the arena "Engine region" must match the Replit publishing geography (user confirmed 2026-12-09 that a wrong region caused the unstable speed).

## Arena game analysis (2026-12-09)
- Game frames are downloadable without login: `https://engine.battlesnake.com/games/<id>` and `/games/<id>/frames?offset=0&limit=100`.
- Vs top public snakes (Tensor Terror Zero, honey_badger): we died at turn 21 from a network timeout (engine repeats last move). We also played passively: circled the corner at length 4 while Tensor ate the center food and reached length 8.
