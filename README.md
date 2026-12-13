# 🍎 YAblo4ko

**English** · [По-русски](README.ru.md)

A Battlesnake that plays the Standard rules by **search**, not by hand-written rules of thumb: it plays out its own death and the opponents' replies several turns ahead, and picks the line that survives longest.

Live profile: [arena.battlesnake.com — YAblo4ko](https://arena.battlesnake.com/battlesnakes/2058f50b-697c-4468-951f-1974f0f401d2/profile)

It was written for a friendly tournament — four rounds of 4-snake games (2v2 squads, placement scored 2/1/0/0) followed by 1v1 playoffs — so it is tuned for two different games at once: **outlast** everyone on a crowded board, and **win duels**.

## The short version

Six things decide how this snake plays:

1. **It assumes the worst reply.** Every candidate move is answered by the opponent's most damaging move, not by a friendly one. A line that survives the worst answer survives anything.
2. **Space is the currency, not food.** The board is split into "cells each snake reaches first" (a Voronoi by arrival turn, on bitboards). Being able to reach more of the board is worth more than a food pellet.
3. **Its tail is an asset, and it knows it.** A body segment is a wall only until it slides away, so "chase your own tail" needs no special code — it is what the space model says is free.
4. **It kills by closing exits.** Holding an opponent in a pocket with one or two ways out is worth more than a head-on, because a head-on into an equal snake is mutual suicide.
5. **The edge is where snakes die.** Both in duels and in crowds it pays a real price for putting its head on the border — the wall takes away half of its options forever.
6. **Depth beats tuning.** The same search compiled to C reaches roughly twice the depth, and that alone was worth more than every weight tweak ever measured here.

Everything below is the detail behind those six sentences, with the self-play numbers that put each default in place.

## Strategy, idea by idea

### 1. Assume the worst reply

`snake/search.py` — iterative-deepening **paranoid alpha-beta**. Our snake is the maximizer; the opponents are the minimizer and answer with the move that hurts us most. The word "paranoid" is the strategy: the snake never assumes a mistake by the enemy.

Two refinements stop paranoia from turning into paralysis:

- **Who is searched.** Opponents within `adversary_radius` (8) cells, at most `max_adversaries` (2). The rest play a cheap deterministic policy — a safe step into the most open square, preferring adjacent food below 40 HP. Searching everyone made the snake shallow; two adversaries buy about one extra ply.
- **Who conspires.** If two searched adversaries are both within `joint_radius` (3) cells they move *jointly* (their Cartesian product), because that pair really can pinch us. Further away, each is searched on its own while the others play their default move. Full joint paranoia in a 4-player game scored **0.62 pts/game**; this "pair pinches, crowd doesn't" version scored **0.88**.

The lesson is worth keeping: the danger in a 4-player game is one nearby snake and one opportunist, not a conspiracy of three.

### 2. Space is the real currency

`snake/evaluate.py::territory` — a simultaneous BFS from every head that returns how many cells each snake reaches first. Cells won by two snakes on the same turn go to the longer one; equal lengths make the cell contested and nobody expands through it.

That number drives almost everything: own space is rewarded, space below our own length is a **trap**, opponents' space is penalized, teammates' existence is worth `800`. The space term is the single most expensive weight (`space = 6.0` per cell), and it earns it — `space 6 / opp_space 4 / contested_food 1.5` together was worth **+0.2 pts/game** as the underdog against three stronger copies, and stayed neutral in equal games.

There is one more trick in the model that matters more than the weights: **stalling**. A snake that already owns `d` cells could have wasted `d` turns inside them, so from turn `d` on it expands from its whole area instead of just the frontier. Without that, a coiled snake looks trapped in its own spiral; with it, it can legitimately reach the body cells that will be freed behind it.

### 3. The tail is not a wall

Dead ends are the most common way a Battlesnake kills itself, and the usual fix is a special case ("if the head can reach the tail, the move is safe"). Here it is not a special case at all: the space model gives every body segment a free-at-turn counter, so the tail cell is simply free in a few turns. A move into the tail is a move into space that is about to open.

The cost of getting this wrong was measured the other way round: "assume snakes next to food will grow next turn" (making bodies free one turn later) **lost duels ~33% vs 67%** against the version without it, and was deleted.

### 4. Never crawl into a room smaller than yourself

If the space a move leads into is smaller than our own length, we will eventually fill it and die. That is the `trapped = 60` penalty per missing cell, and it is aggressive on purpose: it is the difference between "safe this turn" and "alive in ten turns".

Its mirror is the tail check: if our own tail is **not** reachable inside that space while the space is less than twice our length, the pocket is a coffin and costs `tail_unreachable = 120` on top. The search sees tactical traps a few plies deep; this term sees the ones beyond its horizon.

### 5. Kill by closing exits, not by head-on

Head-to-head is decided by length: longer survives, equal kills both. So for a snake that is often not the longest, head-on is a bad trade, and the interesting question becomes **how many ways out the opponent's head has left**. `squeeze = 30` rewards every missing exit below three, which pushes the search into positions that look, from the outside, like a snake being quietly herded into a corner.

`squeeze` alone won **45% vs 37%** of duels and it is one of the three terms that make up the best-tested combination here (`center_pull 15 + edge_multi 40 + squeeze 30`: **0.77 vs 0.68/0.76** as the underdog, **107 vs 97/93** in 2v2). The same idea applies to food: `no_trade` teaches the search that an equal-length adversary will not step onto the food we are stepping onto, because that is mutual death. On the arena the rival took such cells 19% of the time while we took 1% — we were giving away every equally-near pellet for free.

### 6. The edge is where snakes die

Analysis of the games that were lost to the strongest arena rival: in **22 of 28** deaths our head was on the board edge in the last five turns, and the usual pattern was one longer snake running parallel and sealing us against the wall. A wall only removes options; a wall plus a longer snake removes all of them.

So the edge has its own price, and it is mode-specific:

- **Duels** (`duel_edge = 40`, and `duel_edge_opp = 0.5` credited for pushing the opponent there): **56–59%** of duels won over ~270 games versus no penalty; 150 was too much and lost. The opponent being on the edge is worth half of what our own edge costs.
- **Crowds** (`edge_multi = 40`): worth keeping together with the centre pull below — alone, centre and edge without `squeeze` actually lost the underdog test (**0.62**).

### 7. In a crowd: grow, and eat now

A 4-player board punishes the small snake twice: it loses every head-to-head on contact and it gets pushed out of space. Two quirks of search-based snakes had to be fixed to grow properly:

- **Eating was being deferred.** A static evaluation cannot tell "eat this turn" from "eat in three turns", and an early leaf-health reward actively preferred eating late — the snake circled food until it starved. Fix: a search-level bonus for growth, `eat_now * eat_decay ** ply` (`150`, `0.7`), so the same pellet eaten sooner scores higher. With `grow_abs = 60` per segment (capped at 20) this moved **247 vs 185 team points** over 144 games; 100 per segment was too much.
- **Its length lead was being capped too early.** `length_lead` is capped at 3 because being 8 longer than a doomed opponent is not 8 times safer. But that cap also told a *short* snake that catching up was pointless. Hence the separate `grow_target = 8` pull for crowded games, and a much wider "how far behind is acceptable" cap in duels (below).

The crowd also gets a positional pull: `center_pull = 15` for the first `center_turns = 30` turns. It is there for a concrete reason — the strongest public snake opens to the centre, eats about twice as often as we did early, and wins by being two cells closer to every pellet's spawn area.

### 8. Duels are a different game

A 1v1 is a pure space fight: no third snake to profit from a mutual head-on, no crowd to hide in, and a longer enemy can seal you against a wall in a way that is deeper than the search horizon. So a duel gets its own constants:

| Term | Crowd | Duel | Why |
|:---|:---:|:---:|:---|
| `opp_trapped` | 250 | **700** | a trapped opponent in a duel is the whole game |
| `length_behind_cap` | 5 | **20** | with 5 the snake stopped eating at 6 behind and lost to a snake twice its length; 20 won **56% of 176 duels** |
| `duel_edge` | — | **40** | survive being sealed against the wall |
| `opp_space` | 4.0 | 4.0 | in a duel the opponent's space *is* our loss |

The same cap that helps a duel hurts a crowd: `length_behind_cap 20` in 4-player games scored **0.70/0.64** against **0.80/0.86** for 5. One number, two games, opposite answers — which is why the mode is checked explicitly.

### 9. Depth beats tuning

Almost every weight in `Weights` carries a comment with the measurement behind it, and the honest summary of that log is: **search depth matters more than any of them.** Compiling the same search to C (`snake/engine.c`) gave roughly a hundred times more nodes — 4-player depth 3 → 6, duel depth 6 → 11 — and, at an equal time budget, **1.02 vs 0.48 pts/game** in 4-player games and **79%** of duels against the Python version.

The transposition table (`tt`, C only) is the next step on the same axis: same moves, same scores at a fixed depth (46 of 46 arena positions), **2.3× fewer nodes**, 4-player depth 7.2 → 7.75 at 100 ms, and **0.81 vs 0.65** as the underdog.

Weights are still where the strategy lives, but they are the fine adjustment, not the engine of improvement.

### 10. Never time out, never crash

Two failures lose more games than any bad evaluation:

- **A crash.** `brain.choose_move` catches everything, prints the traceback and returns a safe move computed straight from the raw JSON (the adjacent square with the most free neighbours). A missed deadline is usually fatal; a mediocre legal move usually is not.
- **A missed deadline.** A move that arrives after the game's timeout makes the engine repeat our previous move, which in a snake game is often a wall. Hence the adaptive budget below — the snake deliberately thinks *less* than it could.

And one more, because paranoid scores tie a lot: on **~38% of 4-player turns** the best and second-best moves have exactly the same search score (the worst-case reply flattens the differences). Picking among ties by nearest food, then nearest centre (`tie_food`) was worth **0.76 vs 0.68** as the underdog and **108 vs 100** in 2v2 — cheap, and it fixed a real blind spot.

### 11. What lost and got switched off

Kept as `0.0`-weight switches in `Weights` so they can be re-tested without a rewrite:

| Idea | Result |
|:---|:---|
| `food_deny` — reward keeping opponents away from food | won in self-play (0.76 vs 0.62) but made the snake **less hungry than the rival** on the arena |
| "max food priority" (`food_always`, `eat_now` 220–300) | no gain in 4-player, **duels 38–42% vs 53%** |
| `h2h_danger = 400` — panic about equal heads | lost badly, **0.58 vs 0.92** |
| `self_squeeze` — penalize our own low exits | neutral (0.64–0.69 underdog) |
| leaf health reward | made the snake eat **later**, i.e. circle food |
| assuming snakes next to food grow | lost duels **33% vs 67%** |
| `center_nofood`, `food_always` in crowds | neutral or worse |

The pattern: self-play rewards appearing clever, the arena rewards eating and not dying. Changes that touch positioning are re-checked in real games, never accepted on simulator numbers alone.

## How a move is decided

```mermaid
flowchart LR
    A[/POST /move/] --> B[parse board<br/>into ints]
    B --> C[plan time budget<br/>from you.latency]
    C --> D{C engine<br/>loaded?}
    D -- yes --> E[alpha-beta in C]
    D -- no --> F[alpha-beta in Python]
    E --> G[tie-break<br/>equal root scores]
    F --> G
    G --> H[/{"move": dir}/]
    B -.->|any exception| X[fallback: most<br/>open neighbour]
```

1. `server.py` exposes the four API endpoints (`/`, `/start`, `/move`, `/end`) with Flask; the handlers live in `main.py`.
2. `game.parse` flattens the JSON into integers (`cell = y * width + x`, y grows upward like the API), so the hot loops work on ints and bitmasks rather than dicts.
3. `timing.plan_budget` turns the engine-reported `you.latency` into a think budget (see [Adaptive think time](#adaptive-think-time)).
4. The search runs in the [C engine](#the-c-engine) or in Python.
5. Among moves within `0.5` of the best root score, `break_tie` prefers the one closer to food, then closer to the centre (3+ snake games only).

## The search

`snake/search.py`, in the details that matter:

- **Rules, not heuristics.** Every ply is resolved by `game.step`, the exact Standard implementation, so head-to-head, tail vacating, food growth and health loss are all real. The simulator uses the same function, so the search cannot drift away from the rules it is judged by.
- **Time, not depth.** The loop deepens 1, 2, 3… plies until the deadline (`max_depth` 30 is a ceiling). The clock is checked every 16 nodes; a `Timeout` aborts the unfinished iteration and the move from the last *completed* depth is played.
- **Ordering.** The root order and a `best_reply` map (position → best move) persist between iterations, so alpha-beta cuts early.
- **Stopping early.** A forced win (`>= WIN/2`) or a position where every move loses (`<= LOSS/2`) cannot be improved by going deeper.
- **Terminal values.** `WIN = 10_000_000`, `LOSS = -10_000_000`, each ply of delay worth `1000` in the right direction — winning sooner beats winning later. Losing after having killed opponents adds `100 * PLY_BONUS` per corpse, which is exactly what placement scoring rewards: second place pays.

## The evaluation

`snake/evaluate.py` — one static score from the maximizing snake's point of view. Every weight is a plain class attribute, so a variant is a subclass; the simulator accepts overrides from the command line.

| Group | Terms |
|:---|:---|
| **Space** | own space (`space`), trap penalty below own length (`trapped`), unreachable own tail (`tail_unreachable`) |
| **Opponents** | alive (`opp_alive`), their space (`opp_space`), our share of trapping them (`opp_trapped`), exits left at their head (`squeeze`), head-to-head at distance 2 (`h2h_danger` longer/equal, `h2h_threat` shorter) |
| **Length** | lead over the longest opponent (`length_lead`), capped at +3 and at −5 / −20 (crowd / duel) |
| **Food** | unreachable food (`starving`), distance when hungry (`food_hungry`) or when not clearly longest (`food_normal`), flat health term |
| **Crowd** | growth target (`grow_target`, `size`), flat per-segment reward (`grow_abs`), centre pull (`center_pull`), edge penalty (`edge_multi`) |
| **Duel** | separate space/trap weights, edge penalty and edge credit |
| **Search** | `eat_now`/`eat_decay` (eat sooner), `joint_radius`, `adversary_radius`, `max_adversaries`, `tt`, `tie_food` |

Each constant has a comment with the measurement behind it ("3 → 0.68, 6 → 0.76, 10 → 0.57 pts/game", "won 56% of duels"). If you change one, change the comment with it.

## The C engine

`snake/engine.c` is a line-by-line port of `search.py` + `evaluate.py` + `game.step`, compiled on demand by `snake/cengine.py`:

```
cc -O2 -shared -fPIC -o _engine.so engine.c -lm
```

It rebuilds when the source is newer, then returns exactly what the Python searcher would: `(move, depth, nodes, root_scores)`. Faster search means more plies in the same 200 ms, not a different snake. `tests/test_cengine.py` holds the port to that promise: `evaluate` and fixed-depth `search` must match the Python results.

Three constraints before touching either file:

- **`engine.c` keeps its search state in globals**, so one library instance cannot serve two threads. `cengine.py` copies `_engine.so` to a uniquely named file per thread and `dlopen`s that (a distinct file means distinct globals), unlinking it right after loading. Unique names matter: thread idents are reused, and overwriting a still-mapped `.so` segfaults the process.
- **No TLS, no pthread in `engine.c`.** The system `cc` may link a newer glibc than the Python interpreter, and TLS/pthread symbols then fail to load.
- **Limits:** boards up to 128 cells, 8 snakes, body up to 100 segments; anything larger falls back to Python. `SNAKE_ENGINE=py` forces Python everywhere.

## Adaptive think time

`snake/timing.py` — the engine reports, every turn, how long our previous `/move` took end to end (`you.latency`). We know how long we computed, so `latency - compute` is the network/proxy overhead actually paid. A short history of samples (per game and snake, in temp files, shared between gunicorn workers) gives a typical value and a worst recent one:

```python
budget = max(MIN_THINK_MS, min(
    MAX_THINK_MS,                     # never think longer than this
    TARGET_LATENCY_MS - typical,      # keep total latency steady
    timeout - SAFETY_MS - high,       # never risk a timeout
))
```

| Variable | Default | Meaning |
|:---|:---:|:---|
| `TARGET_LATENCY_MS` | `330` | total response time to aim for |
| `MAX_THINK_MS` | `210` | hard cap on our own compute |
| `MIN_THINK_MS` | `30` | never search less than this |
| `SAFETY_MS` | `80` | margin kept from the game timeout |
| `DEFAULT_OVERHEAD_MS` | `200` | assumed overhead on the first turn |
| `TIMEOUT_OVERHEAD_MS` | `300` | assumed overhead after a timeout |
| `SNAKE_ENGINE` | `c` | `py` disables the C engine |
| `PORT` | `8000` | HTTP port |

A timed-out turn is recorded as a large overhead, which keeps the snake conservative for a few turns.

## The rules implementation

`snake/game.py` — one turn of Standard, in the order the engine applies it:

1. every snake moves, loses 1 HP, and a snake landing on food heals to 100 and grows — the doubled cell is the new tail, so the tail does **not** vacate this turn (a "stacked tail" is detected by `body[-1] == body[-2]`);
2. food respawns (simulator only, official behaviour: minimum 1 food, 15% chance per turn for another);
3. eliminations: out of health and out of bounds first, then body collisions, then head-to-head — a longer or equal head kills the shorter one, equal heads kill both. Applying them in this order is what makes two dying snakes head-to-head come out right.

`blocked_cells` marks the cells certainly occupied next turn; a tail that will move is *not* blocked, which is the whole "move into your own tail" trick.

## Local simulator

`simulate.py` plays whole games between bots through the same JSON the server receives and scores them like the tournament (1st = 2 points, 2nd = 1, simultaneous deaths share the average). It runs on all cores.

```sh
python simulate.py --snakes ours,ours,greedy,greedy --games 40   # 4-player
python simulate.py --snakes ours,greedy --games 40               # duels
python simulate.py --snakes ours,ours --games 20 --budget-ms 100
```

Slots can be more than bot names:

| Slot syntax | Meaning |
|:---|:---|
| `ours` | this snake |
| `ours:space=5;opp_space=2` | the same snake with `Weights` overridden (any attribute) |
| `greedy`, `random` | reference bots from `snake/bots.py` |
| `pkg:snake_v1` | another version of the snake, imported as a module (`--extra-path DIR`) |
| `anything@80` | that bot thinking 80 ms per move |

The underdog test — one weak copy against three strong ones — is `ours@20,pkg:X@80,pkg:X@80,pkg:X@80`, and it is the test that matters most, because on the arena we are the underdog: the snake is given less depth than its rivals while games are running concurrently.

Self-play is a filter, not a proof. It cannot imitate a specific opponent, and more than one idea that won there lost in real games (see [What lost](#11-what-lost-and-got-switched-off)). Differences under ~10% need 100+ games to be real; 28-game runs measure noise.

## Tests

```sh
python -m unittest discover tests
```

- `test_brain.py` — avoids walls, longer heads and dead-end pockets; takes food when starving; attacks a shorter snake in a corridor; sees a third nearby snake; breaks ties towards food; returns a safe move on a broken request.
- `test_cengine.py` — C and Python evaluation and fixed-depth search agree; threads get independent engines; the transposition table does not change results.
- `test_timing.py` — fast network gets the full budget, slow network shrinks it below the timeout, a timeout sample forces the minimum.

## Running it

```sh
pip install -r requirements.txt
python main.py                  # http://0.0.0.0:8000
gunicorn -k gthread wsgi:app    # production
```

Check that it answers:

```sh
curl localhost:8000/
# {"apiversion":"1","author":"krplo","color":"#9ED8FF","head":"beluga","tail":"round-bum","version":"1.0.0"}
```

Play against it locally with the [Battlesnake CLI](https://github.com/BattlesnakeOfficial/rules/tree/main/cli):

```sh
battlesnake play -W 11 -H 11 --name YAblo4ko --url http://localhost:8000 -g solo --browser
```

Deployment notes: use a long-running process (gunicorn with `gthread`, not a serverless cold start — a cold start is a missed deadline), and pick the arena engine region close to the host: the adaptive budget is calibrated on a few hundred milliseconds of overhead, not a second.

## Layout

| Path | What |
|:---|:---|
| `main.py` | API handlers and appearance |
| `server.py`, `wsgi.py` | Flask app, production entry point |
| `snake/brain.py` | move decision, tie-break, fallback |
| `snake/search.py` | iterative-deepening paranoid alpha-beta |
| `snake/evaluate.py` | position evaluation and all weights |
| `snake/game.py` | board model and exact Standard rules |
| `snake/engine.c`, `snake/cengine.py` | C port of the search and its ctypes bridge |
| `snake/timing.py` | adaptive think budget |
| `snake/bots.py`, `simulate.py` | reference opponents and the local simulator |
| `tests/` | unit tests |
| `.agents/memory/` | working notes: tournament format, rival analysis, tuning log |

## Notes for whoever edits this next

- **`engine.c` mirrors Python; keep them in sync.** Any change to `search.py`, `evaluate.py` or `game.step` must be repeated in `engine.c`, and a new weight must be added to `WEIGHT_NAMES` (`cengine.py`) *and* to the `W_*` enum in `engine.c` in the same order. The C version is what actually plays.
- **Tuning lives in `Weights`.** Keep the evidence next to the number. Measure with ≥40 games, in both modes, rerunning the baseline in the same session — baselines drift by ~0.08 underdog points between sessions.
- **The clock is part of the strategy.** A deeper search that answers late is a worse snake than a shallow one that answers in time.
