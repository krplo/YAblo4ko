"""Iterative-deepening paranoid alpha-beta search.

Our snake is the maximizing player. The nearest opponents (at most
`max_adversaries`) are the minimizing player and choose their joint move
after seeing ours, which is pessimistic and therefore safe. Snakes far away
are moved by a cheap deterministic policy so the search stays fast.
Moves are resolved with the real Standard rules (`game.step`), so
head-to-head collisions, eating and tails are handled exactly.
"""
from __future__ import annotations

import time

from .evaluate import LOSS, WIN, Weights, evaluate
from .game import DIRECTIONS, State, blocked_cells, neighbor_table, safe_moves, step

DRAW = LOSS // 2
PLY_BONUS = 1000


class Timeout(Exception):
    pass


class Searcher:
    def __init__(
        self,
        state: State,
        me_id: str,
        deadline: float,
        teammates: frozenset = frozenset(),
        max_adversaries: int = 3,
        adversary_radius: int | None = None,
        max_depth: int = 30,
        weights=Weights,
    ):
        self.root = state
        self.me_id = me_id
        self.deadline = deadline
        self.teammates = teammates
        self.max_depth = max_depth
        self.weights = weights
        self.nodes = 0
        self.depth_reached = 0
        self.root_scores: dict = {}
        if adversary_radius is None:
            adversary_radius = int(getattr(weights, "adversary_radius", 8))
        self.bg_food_health = getattr(weights, "bg_food_health", 40)
        self.joint_radius = getattr(weights, "joint_radius", 3)
        self.eat_now = getattr(weights, "eat_now", 0.0)
        self.eat_decay = getattr(weights, "eat_decay", 0.7)
        self.no_trade = getattr(weights, "no_trade", 0)

        me = state.get(me_id)
        others = [s for s in state.snakes if s.id != me_id]
        self.root_opp_count = sum(1 for s in others if s.id not in teammates)
        # Closest (and, on ties, longest) snakes first.
        others.sort(key=lambda s: (state.manhattan(s.head, me.head), -s.length))
        if len(others) == 1:
            adv = others
        else:
            adv = [s for s in others if state.manhattan(s.head, me.head) <= adversary_radius]
            adv = adv[:max_adversaries]
        self.adversary_ids = frozenset(s.id for s in adv)
        self.best_reply: dict = {}  # position key -> our best move (move ordering)

    # ------------------------------------------------------------------ helpers
    def _check_time(self):
        self.nodes += 1
        if (self.nodes & 15) == 0 and time.perf_counter() > self.deadline:
            raise Timeout()

    def _moves(self, state: State, snake, blocked) -> list:
        moves = [d for d, _ in safe_moves(state, snake, blocked)]
        if not moves:
            nbrs = neighbor_table(state.width, state.height)[snake.head]
            moves = [nbrs[0][0]] if nbrs else [DIRECTIONS[0]]
        return moves

    def _background_move(self, state: State, snake, blocked) -> str:
        """Safe move into the most open square (adjacent food when low on health)."""
        nbrs = neighbor_table(state.width, state.height)
        best, best_free = None, -1
        for d, c in safe_moves(state, snake, blocked):
            free = sum(1 for _, nc in nbrs[c] if nc not in blocked)
            if c in state.food and snake.health < self.bg_food_health:
                free += 2
            if free > best_free:
                best, best_free = d, free
        return best or self._moves(state, snake, blocked)[0]

    def _terminal(self, state: State, ply: int):
        me = state.get(self.me_id)
        opp_alive = sum(1 for s in state.snakes if s.id != self.me_id and s.id not in self.teammates)
        if me is None:
            if not state.snakes:
                return DRAW + ply * PLY_BONUS
            dead_opps = self.root_opp_count - opp_alive
            return LOSS + ply * PLY_BONUS + dead_opps * 100 * PLY_BONUS
        if len(state.snakes) == 1:
            return WIN - ply * PLY_BONUS
        return None

    # ------------------------------------------------------------------ search
    def _key(self, state: State):
        return (tuple(tuple(s.body) for s in state.snakes), frozenset(state.food))

    def _max(self, state: State, depth: int, ply: int, alpha: float, beta: float) -> float:
        self._check_time()
        t = self._terminal(state, ply)
        if t is not None:
            return t
        if depth == 0:
            return evaluate(state, self.me_id, self.teammates, self.weights)
        blocked = blocked_cells(state)
        me = state.get(self.me_id)
        moves = self._moves(state, me, blocked)
        key = self._key(state) if len(moves) > 1 else None
        if key is not None:
            hint = self.best_reply.get(key)
            if hint in moves and moves[0] != hint:
                moves.remove(hint)
                moves.insert(0, hint)
        best = float("-inf")
        best_move = moves[0]
        for m in moves:
            v = self._min(state, blocked, m, depth, ply, alpha, beta)
            if v > best:
                best = v
                best_move = m
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        if key is not None:
            self.best_reply[key] = best_move
        return best

    def _reply_sets(self, state: State, blocked, my_move: str):
        """Yield dicts of opponent moves the minimizing player considers.

        * Every snake not explicitly searched plays a default reply: a safe
          move into the most open square.
        * With 2+ adversaries close to us (distance <= 3) the two closest move
          jointly (they can pinch us); otherwise each adversary is searched on
          its own while the others play their default reply. This keeps the
          4-player search from assuming everybody conspires against us.
        """
        me = state.get(self.me_id)
        nbrs = neighbor_table(state.width, state.height)
        my_target = -1
        for d, c in nbrs[me.head]:
            if d == my_move:
                my_target = c

        defaults = {}
        searched = []
        for s in state.snakes:
            if s.id == self.me_id:
                continue
            defaults[s.id] = self._background_move(state, s, blocked)
            if s.id in self.adversary_ids:
                opts = self._moves(state, s, blocked)
                opts.sort(key=lambda d: _dist_after(state, s.head, d, my_target))
                if (self.no_trade and len(opts) > 1 and len(state.snakes) > 2 and my_target in state.food
                        and len(s.body) == len(me.body)
                        and _dist_after(state, s.head, opts[0], my_target) == 0):
                    opts = opts[1:]  # contested food, equal length: it won't trade its life for ours
                searched.append((state.manhattan(s.head, me.head), s.id, opts))
        searched.sort(key=lambda t: t[0])

        if not searched:
            yield defaults
            return
        close = [t for t in searched if t[0] <= self.joint_radius]
        if len(close) >= 2:
            (_, a, a_opts), (_, b, b_opts) = close[0], close[1]
            for ma in a_opts:
                for mb in b_opts:
                    moves = dict(defaults)
                    moves[a] = ma
                    moves[b] = mb
                    yield moves
            rest = [t for t in searched if t[1] not in (a, b)]
        else:
            rest = searched
        for _, sid, opts in rest:
            for m in opts:
                moves = dict(defaults)
                moves[sid] = m
                yield moves

    def _min(self, state, blocked, my_move, depth, ply, alpha, beta) -> float:
        worst = float("inf")
        bonus_on = self.eat_now and len(state.snakes) > 2
        my_len = len(state.get(self.me_id).body)
        for moves in self._reply_sets(state, blocked, my_move):
            moves[self.me_id] = my_move
            child = step(state, moves)
            bonus = 0.0
            if bonus_on:
                me = child.get(self.me_id)
                if me is not None and len(me.body) > my_len:
                    bonus = self.eat_now * self.eat_decay ** ply
            if bonus:
                v = self._max(child, depth - 1, ply + 1, alpha - bonus, beta - bonus) + bonus
            else:
                v = self._max(child, depth - 1, ply + 1, alpha, beta)
            if v < worst:
                worst = v
            if worst < beta:
                beta = worst
            if alpha >= beta:
                break
        return worst

    def _root(self, depth: int, order: list) -> dict:
        state = self.root
        blocked = blocked_cells(state)
        scores = {}
        alpha = float("-inf")
        for m in order:
            v = self._min(state, blocked, m, depth, 0, alpha, float("inf"))
            scores[m] = v
            if v > alpha:
                alpha = v
        return scores

    def best_move(self) -> str:
        state = self.root
        me = state.get(self.me_id)
        blocked = blocked_cells(state)
        order = self._moves(state, me, blocked)
        if len(order) == 1:
            self.root_scores = {order[0]: 0}
            return order[0]
        best = order[0]
        for depth in range(1, self.max_depth + 1):
            try:
                scores = self._root(depth, order)
            except Timeout:
                break
            self.depth_reached = depth
            self.root_scores = scores
            order = sorted(order, key=lambda m: -scores[m])
            best = order[0]
            top = scores[best]
            # Decided: a forced win, or every move loses even in the best case.
            if top >= WIN // 2 or top <= LOSS // 2:
                break
        return best


def _dist_after(state: State, head: int, direction: str, target: int) -> int:
    for d, c in neighbor_table(state.width, state.height)[head]:
        if d == direction:
            return state.manhattan(c, target)
    return 999
