# Battlesnake (krplo)

Python/Flask Battlesnake server for a tournament: 4 rounds of 4-snake games
(2 teams x 2 snakes, Standard rules, 11x11; 1st = 2 pts, 2nd = 1 pt),
then 1v1 playoffs (QF/SF single duel, final Bo5).

## Layout
- `main.py` – API handlers + appearance (`info`); `server.py` – Flask app; `wsgi.py` – production entry.
- `snake/game.py` – board model + exact Standard rules (`step`), shared by search and simulator.
- `snake/evaluate.py` – position evaluation (Voronoi space, traps, tail reachability, length, food, head-to-head).
- `snake/search.py` – iterative-deepening paranoid alpha-beta (nearest 2 opponents adversarial, others simple policy).
- `snake/brain.py` – time budget (`MAX_THINK_MS`=330, `LATENCY_MARGIN_MS`=170 env vars) and move choice.
- `snake/bots.py`, `simulate.py` – reference bots and local tournament simulator.
- `tests/` – `python -m unittest discover tests`.

## Running
- Dev workflow: `PORT=5000 python main.py`.
- Simulator: `python simulate.py --snakes ours,ours,greedy,greedy --games 40`.
- Deploy: Reserved VM with gunicorn (no cold starts, which would cause move timeouts).

## Notes
- Teammates are only recognized via the `squad` field; in plain Standard games every other snake is treated as an opponent.
