# Battlesnake (krplo)

Python/Flask Battlesnake server for a tournament: 4 rounds of 4-snake games
(2 teams x 2 snakes, Standard rules, 11x11; 1st = 2 pts, 2nd = 1 pt),
then 1v1 playoffs (QF/SF single duel, final Bo5).

## Layout
- `main.py` – API handlers + appearance (`info`); `server.py` – Flask app; `wsgi.py` – production entry.
- `snake/game.py` – board model + exact Standard rules (`step`), shared by search and simulator.
- `snake/evaluate.py` – position evaluation (bitboard Voronoi space with stalling, traps, tail reachability, length, food, head-to-head, duel weights).
- `snake/search.py` – iterative-deepening alpha-beta. Up to 2 nearest opponents searched (`max_adversaries`); the 2 closest (<=3 cells) move jointly, others one at a time; unsearched snakes play a safe default move into the most open square. In 3+ snake games the snake pushes to grow (`grow_target`, `grow_abs`) and the search adds a decaying bonus for each food eaten (`eat_now * eat_decay**ply`) so it eats now instead of circling food. (`food_deny`, cutting opponents off from food, exists but is off.) In 3+ snake games it also pulls to the centre for the first 30 turns (`center_pull`, `center_turns`) and avoids the edge (`edge_multi`); in all games it rewards holding opponents with 1-2 exits (`squeeze`). In duels it avoids the board edge (`duel_edge`) because longer opponents seal it against the wall.
- `snake/engine.c` + `snake/cengine.py` – C port of search/evaluate/rules (identical results, ~100x faster; built with `cc` on import, one library copy per thread because the C code uses globals). `brain.py` uses it by default (`SNAKE_ENGINE=py` forces Python). **Any change to evaluate.py/search.py/game.step must be mirrored in engine.c** (and new weights added to `WEIGHT_NAMES`); `tests/test_cengine.py` checks they match.
- `snake/brain.py` – move choice; `snake/timing.py` – adaptive think budget from the engine-reported `you.latency` (target total `TARGET_LATENCY_MS`=330, `MAX_THINK_MS`=210, `SAFETY_MS`=80; history shared between gunicorn workers via temp files).
- `snake/bots.py`, `simulate.py` – reference bots and local tournament simulator.
- `tests/` – `python -m unittest discover tests`.

## Running
- Dev workflow: `PORT=5000 python main.py`.
- Simulator: `python simulate.py --snakes ours,ours,greedy,greedy --games 40`. Per-bot think time: `<bot>@<ms>`; underdog test vs stronger copies: `ours@20,pkg:X@80,pkg:X@80,pkg:X@80`.
  Weight variants: `ours:length_lead=150;space=5`; other versions: `--extra-path DIR --snakes ours,pkg:<package>`.
- `brain.choose_move` never raises: on any error it returns a safe fallback move.
- Deploy: Reserved VM with gunicorn (no cold starts, which would cause move timeouts).

## Notes
- Teammates are only recognized via the `squad` field; in plain Standard games every other snake is treated as an opponent.
