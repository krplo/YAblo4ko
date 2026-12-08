---
name: Simulator tuning results
description: What was tried in the Battlesnake evaluation/search and how it scored in self-play, to avoid repeating dead ends
---
- Assuming snakes next to food will grow (body frees one turn later) LOST duels badly vs the version without it (~33% vs 67%). Removed.
- Independent-adversary search (joint only for 2 closest within 3 cells) + lethal default reply beat full paranoid joint search in 4-player self-play (0.88 vs 0.62 pts/game).
- Duel weight variants (opp space 1.5..6, trapped 250..1000), length_lead 150, food_normal 6: all within noise (±7%) of current weights at 56 games.

**Why:** self-play differences under ~10% need 100+ games to be real; don't trust 28-game runs.
**How to apply:** compare new ideas with `simulate.py` vs a saved copy (`pkg:`), 42+ games, both duel and 4-player.
