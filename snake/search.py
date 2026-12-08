"""Iterative-deepening paranoid alpha-beta search.

Our snake is the maximizing player. The nearest opponents (at most
`max_adversaries`) are the minimizing player and choose their joint move
after seeing ours, which is pessimistic and therefore safe. Snakes far away
are moved by a cheap deterministic policy so the search stays fast.
Moves are resolved with the real Standard rules (`game.step`), so
head-to-head collisions, eating and tails are handled exactly.
"""
from __future__ import annotations

import itertools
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
        max_adversaries: int = 2,
        adversary_radius: int = 8,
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

        me = state.get(me_id)
        others = [s for s in state.snakes if s.id != me_id]
        self.root_opp_count = sum(1 for s in others if s.id not in teammates)
        others.sort(key=lambda s: state.manhattan(s.head, me.head))
        if len(others) == 1:
            adv = others
        else:
            adv = [s for s in others if state.manhattan(s.head, me.head) <= adversary_radius]
            adv = adv[:max_adversaries]
        self.adversary_ids = frozenset(s.id for s in adv)

    # ------------------------------------------------------------------ helpers
    def _check_time(self):
        self.nodes += 1
        if (self.nodes & 63) == 0 and time.perf_counter() > self.deadline:
            raise Timeout()

    def _moves(self, state: State, snake, blocked) -> list:
        moves = [d for d, _ in safe_moves(state, snake, blocked)]
        if not moves:
            nbrs = neighbor_table(state.width, state.height)[snake.head]
            moves = [nbrs[0][0]] if nbrs else [DIRECTIONS[0]]
        return moves

    def _background_move(self, state: State, snake, blocked) -> str:
        nbrs = neighbor_table(state.width, state.height)
        best, best_free = None, -1
        for d, c in safe_moves(state, snake, blocked):
            free = sum(1 for _, nc in nbrs[c] if nc not in blocked)
            if c in state.food and snake.health < 40:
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
    def _max(self, state: State, depth: int, ply: int, alpha: float, beta: float) -> float:
        self._check_time()
        t = self._terminal(state, ply)
        if t is not None:
            return t
        if depth == 0:
            return evaluate(state, self.me_id, self.teammates, self.weights)
        blocked = blocked_cells(state)
        me = state.get(self.me_id)
        best = float("-inf")
        for m in self._moves(state, me, blocked):
            v = self._min(state, blocked, m, depth, ply, alpha, beta)
            if v > best:
                best = v
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        return best

    def _min(self, state, blocked, my_move, depth, ply, alpha, beta) -> float:
        moves = {self.me_id: my_move}
        adv_options = []
        me = state.get(self.me_id)
        for s in state.snakes:
            if s.id == self.me_id:
                continue
            if s.id in self.adversary_ids:
                opts = self._moves(state, s, blocked)
                # Try aggressive replies (towards our head) first: better pruning.
                opts.sort(key=lambda d: _dist_after(state, s.head, d, me.head))
                adv_options.append((s.id, opts))
            else:
                moves[s.id] = self._background_move(state, s, blocked)

        worst = float("inf")
        ids = [sid for sid, _ in adv_options]
        for combo in itertools.product(*[opts for _, opts in adv_options]):
            for sid, d in zip(ids, combo):
                moves[sid] = d
            child = step(state, moves)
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
