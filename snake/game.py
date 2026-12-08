"""Compact Battlesnake game model and an implementation of the Standard rules.

Cells are stored as integers: index = y * width + x (y grows upward, like the
Battlesnake API). The same `step` function is used both by the search inside
the snake and by the local simulator, so both obey exactly the same rules.
"""
from __future__ import annotations

import random
import typing

UP, DOWN, LEFT, RIGHT = "up", "down", "left", "right"
DIRECTIONS = (UP, DOWN, LEFT, RIGHT)
DELTAS = {UP: (0, 1), DOWN: (0, -1), LEFT: (-1, 0), RIGHT: (1, 0)}

MAX_HEALTH = 100
MINIMUM_FOOD = 1
FOOD_SPAWN_CHANCE = 0.15

_NEIGHBOR_CACHE: dict = {}


def neighbor_table(width: int, height: int):
    """For every cell: list of (direction, neighbor_cell) inside the board."""
    key = (width, height)
    table = _NEIGHBOR_CACHE.get(key)
    if table is None:
        table = []
        for idx in range(width * height):
            x, y = idx % width, idx // width
            entries = []
            for d in DIRECTIONS:
                dx, dy = DELTAS[d]
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height:
                    entries.append((d, ny * width + nx))
            table.append(tuple(entries))
        table = tuple(table)
        _NEIGHBOR_CACHE[key] = table
    return table


_CELL_CACHE: dict = {}


def neighbor_cells(width: int, height: int):
    """For every cell: tuple of neighbor cell indices (no directions; faster for BFS)."""
    key = (width, height)
    table = _CELL_CACHE.get(key)
    if table is None:
        table = tuple(tuple(c for _, c in entry) for entry in neighbor_table(width, height))
        _CELL_CACHE[key] = table
    return table


class Snake:
    __slots__ = ("id", "name", "squad", "body", "health")

    def __init__(self, id: str, body: list, health: int, name: str = "", squad: str = ""):
        self.id = id
        self.body = body
        self.health = health
        self.name = name
        self.squad = squad

    @property
    def head(self) -> int:
        return self.body[0]

    @property
    def length(self) -> int:
        return len(self.body)

    def tail_moves(self) -> bool:
        """The tail frees its cell next turn unless the snake just ate (stacked tail)."""
        return len(self.body) < 2 or self.body[-1] != self.body[-2]

    def __repr__(self) -> str:
        return f"Snake({self.name or self.id}, len={len(self.body)}, hp={self.health})"


class State:
    __slots__ = ("width", "height", "snakes", "food", "turn")

    def __init__(self, width: int, height: int, snakes: list, food: set, turn: int = 0):
        self.width = width
        self.height = height
        self.snakes = snakes
        self.food = food
        self.turn = turn

    def get(self, snake_id: str) -> typing.Optional[Snake]:
        for s in self.snakes:
            if s.id == snake_id:
                return s
        return None

    def xy(self, idx: int) -> tuple:
        return idx % self.width, idx // self.width

    def manhattan(self, a: int, b: int) -> int:
        w = self.width
        return abs(a % w - b % w) + abs(a // w - b // w)


def parse(game_state: dict) -> tuple:
    """Convert an API request body into (State, my_snake_id)."""
    board = game_state["board"]
    width, height = board["width"], board["height"]

    def idx(p):
        return p["y"] * width + p["x"]

    snakes = [
        Snake(
            s["id"],
            [idx(p) for p in s["body"]],
            s["health"],
            s.get("name", ""),
            s.get("squad", "") or "",
        )
        for s in board["snakes"]
    ]
    food = {idx(p) for p in board.get("food", [])}
    return State(width, height, snakes, food, game_state.get("turn", 0)), game_state["you"]["id"]


def current_direction(snake: Snake, width: int) -> str:
    """Direction the snake moved last turn (what the engine uses on timeout)."""
    if len(snake.body) < 2 or snake.body[0] == snake.body[1]:
        return UP
    h, n = snake.body[0], snake.body[1]
    dx = h % width - n % width
    dy = h // width - n // width
    if dx == 1:
        return RIGHT
    if dx == -1:
        return LEFT
    if dy == -1:
        return DOWN
    return UP


def blocked_cells(state: State) -> set:
    """Cells that are certainly occupied next turn (tails that will move are free)."""
    blocked = set()
    for s in state.snakes:
        body = s.body
        if s.tail_moves():
            blocked.update(body[:-1])
        else:
            blocked.update(body)
    return blocked


def safe_moves(state: State, snake: Snake, blocked: set) -> list:
    """Moves that do not hit a wall or a body (head-to-head is not considered)."""
    nbrs = neighbor_table(state.width, state.height)[snake.body[0]]
    return [(d, c) for d, c in nbrs if c not in blocked]


def step(state: State, moves: dict, rng: typing.Optional[random.Random] = None) -> State:
    """Apply one turn of Standard rules. Eliminated snakes are removed.

    If `rng` is given, food is spawned the way the official Standard map does
    (minimum 1 food, 15% spawn chance); otherwise no food is spawned (search).
    """
    width, height = state.width, state.height
    food = state.food
    eaten = set()
    moved = []

    # 1. Move every snake, reduce health, feed.
    for s in state.snakes:
        d = moves.get(s.id) or current_direction(s, width)
        dx, dy = DELTAS[d]
        h = s.body[0]
        x, y = h % width + dx, h // width + dy
        new_head = y * width + x if (0 <= x < width and 0 <= y < height) else -1
        body = [new_head]
        body.extend(s.body[:-1])
        health = s.health - 1
        if new_head in food:
            health = MAX_HEALTH
            body.append(body[-1])
            eaten.add(new_head)
        moved.append(Snake(s.id, body, health, s.name, s.squad))

    new_food = food - eaten if eaten else set(food)

    # 2. Spawn food (simulator only).
    if rng is not None:
        to_spawn = 0
        if len(new_food) < MINIMUM_FOOD:
            to_spawn = MINIMUM_FOOD - len(new_food)
        elif rng.random() < FOOD_SPAWN_CHANCE:
            to_spawn = 1
        if to_spawn:
            occupied = set(new_food)
            for s in moved:
                occupied.update(s.body)
            empty = [c for c in range(width * height) if c not in occupied]
            rng.shuffle(empty)
            new_food.update(empty[:to_spawn])

    # 3. Eliminations: out of health / out of bounds first ...
    alive = [s for s in moved if s.health > 0 and s.body[0] >= 0]

    # ... then body and head-to-head collisions against the remaining snakes.
    bodies = set()
    for s in alive:
        bodies.update(s.body[1:])
    survivors = []
    for s in alive:
        head = s.body[0]
        if head in bodies:
            continue
        lost = False
        my_len = len(s.body)
        for o in alive:
            if o is not s and o.body[0] == head and len(o.body) >= my_len:
                lost = True
                break
        if not lost:
            survivors.append(s)

    return State(width, height, survivors, new_food, state.turn + 1)
