---
name: Simulator tuning results
description: What was tried in the Battlesnake evaluation/search and how it scored in self-play, to avoid repeating dead ends
---
- Assuming snakes next to food will grow (body frees one turn later) LOST duels badly vs the version without it (~33% vs 67%). Removed.
- Independent-adversary search (joint only for 2 closest within 3 cells) + lethal default reply beat full paranoid joint search in 4-player self-play (0.88 vs 0.62 pts/game).
- Duel weight variants (opp space 1.5..6, trapped 250..1000), length_lead 150, food_normal 6: all within noise (±7%) of current weights at 56 games.

**Why:** self-play differences under ~10% need 100+ games to be real; don't trust 28-game runs.
**How to apply:** compare new ideas with `simulate.py` vs a saved copy (`pkg:`), 42+ games, both duel and 4-player.
- 4-player vs saved base (126-140 games each, Dec 2026): unsearched snakes playing a plain safe move instead of the lethal head-to-head default gained ~+0.08 pts/game (kept). Early-growth push (grow to 8) was ±noise in self-play but kept because strong arena snakes out-eat us. Center pull (center=3) lost slightly; rejected. Adding a pull to the nearest food even outside our Voronoi area (contested_food=0.5) gave the best result: 0.89 vs 0.61 over 70 games.
- Duels (Dec 2026, vs Tensor Terror Zero loss): length_behind_cap 5 -> 20 won 56% over 176 duel games vs old; kept. length_lead=150 lost (40-45%); length_lead_cap=6 and food_normal=6 neutral. Python search speed micro-opts in territory() gave no gain.
- Duel edge penalty (head on border, half credit when opponent is on border): 30-60 won 56-59% over ~270 duels vs none; vs a greedy-growth sparring bot 44% -> 49%. 150 lost. Kept 40. Center pull (duel_center=10) neutral. Arena losses to Tensor are mostly edge cut-offs by a longer snake.
- 4-player (Dec 2026): length_behind_cap 20 LOST vs 5 (0.70/0.64 vs 0.80/0.86 over 144 games) -> cap is mode-specific (5 multi, 20 duel). Neutral in 4p: multi_edge=40, grow_target=12, packing/hug bonus when cramped (also neutral in duels). h2h_danger=400 lost badly (0.58 vs 0.92).
- C engine (Dec 2026): same algorithm, ~100x nodes (4p depth 3->6, duel 6->11). vs Python at equal budget: 4p 1.02 vs 0.48 pts/game, duels 79%. Search depth beats any weight tweak tried.
- Arena vs Tensor (Dec 2026): we stayed short because eating was deferred inside the search horizon and length_lead is capped when far behind. Fix that worked (3+ snakes only): flat per-segment reward grow_abs=60 (cap 20) + multi_health=6 per hp (eat now > eat later): 247 vs 185 team pts over 144 games. 100/10 was too much. Opponents-always-eat in background policy: neutral.
- Underdog test (1 ours@20ms vs 3 current@80ms, `@ms` suffix in simulate.py) mimics arena vs Tensor (~0.65 pts vs fair 0.75). center=3, multi_edge=40 and both: all within noise over 144 games (sd of 72-game mean ~0.1). Arena traps (wall-parallel seal, pocket corners) are deeper than 8-11 plies; weight tweaks did not fix them.
- Food procrastination (Dec 2026): leaf eval can't tell "eat now" from "eat at last ply", and a leaf health reward (multi_health) actively preferred eating LATE -> snake circled food. Fix: search-level bonus eat_now*eat_decay**ply when our length grows (150, 0.7), multi_health=0. Paranoid trapped/h2h swings (~100s) outweigh small eval tweaks; check PV before tuning.
- Arena vs Tensor (Dec 2026): our snake is the underdog (prod depth 4-5 with concurrent games), so judge 4-player changes by the 1-vs-3-stronger test. space 6 + opp_space 4 + contested_food 1.5 together: +0.2 pts/game there, neutral in equal 2v2/duel. grow_target=10/food_grow=12 neutral.

- max_adversaries 2 vs 3 (Dec 2026): underdog 1-vs-3 equal (0.62 both, 144 games); 2v2 119-97 (72 games). Adopted 2 for +1 ply depth on the arena.
- food_deny=6 won in sim (underdog 0.76 vs 0.62; 2v2 110-106) but user saw it less hungry vs Tensor on the arena; reverted to 0 at user's request. Sim opponents are our copies, not Tensor. Early aggression (food weights x2 for first 25 turns) gave nothing (0.67, with deny 0.65) and was removed. Arena: Tensor reaches length 6 by turn ~24, we by ~43.
- no_trade=1 (opponents of equal length assumed not to take a mutual head-on) enabled for an arena trial at user's request; not validated in sim.
- Dec 2026 vs stronger copies (2.5-4x think time): adopted center_pull=15 (turns <30, 3+ snakes) + edge_multi=40 (3+) + squeeze=30 together: underdog 0.77 vs 0.68/0.76, 2v2 107 vs 97/93; squeeze alone duel 45% vs 37%. Center+edge without squeeze lost underdog (0.62). Neutral/off: self_squeeze (own exits) 40/100, food_always 4, center_nofood 15. Baseline repeats differ by ~0.08 underdog and ~5 team pts -> always rerun the baseline in the same session.

## Value transposition table (tt weight, C only) — adopted 2026-12-10
- Same move/score as no-table at fixed depth (46/46 arena positions); 2.3x fewer nodes; 4p depth @100ms 7.2 -> 7.75.
- Sim vs published (rivals 2.5-4x time): underdog 0.81 vs 0.65, 2v2 team 108 vs 94, duel 44% vs 40%.
- Python has no table: parity tests must force tt=0.
- Root tie-break (tie_food, brain.py, 3+ snakes): paranoid search gives exactly equal root scores on ~38% of 4p turns; picking nearest food then centre among ties: underdog 0.76 vs 0.68, 2v2 108 vs 100. Adopted 2026-12-10.
- "Max food priority" at user's request (food_always 5-10, eat_now 220-300, food_grow 12-16): 4p no better than tie-break alone, 2v2 92 vs 100 (strong), duels 38-42% vs 53% (food_always hurts duels). Not adopted.
