"""Scenario tests for the move logic. Run: python -m unittest discover tests"""
import unittest

from snake.brain import choose_move
from snake.game import Snake, State, parse, step


def snake_json(sid, cells, health=90):
    body = [{"x": x, "y": y} for x, y in cells]
    return {"id": sid, "name": sid, "health": health, "body": body, "head": body[0],
            "length": len(body), "latency": "0", "shout": "", "squad": ""}


# A harmless opponent in the far corner: with no opponents at all the game is already won.
FAR = snake_json("far", [(10, 10), (9, 10), (8, 10)], health=100)


def game(me, others, food=(), w=11, h=11):
    snakes = [me] + (list(others) or [FAR])
    return {
        "game": {"id": "t", "ruleset": {"name": "standard"}, "timeout": 500},
        "turn": 10,
        "board": {"width": w, "height": h, "food": [{"x": x, "y": y} for x, y in food],
                  "hazards": [], "snakes": snakes},
        "you": me,
    }


def best(gs):
    return choose_move(gs, budget_ms=150, verbose=False)["move"]


class RulesTest(unittest.TestCase):
    def test_head_to_head_shorter_dies(self):
        state, _ = parse(game(snake_json("a", [(5, 5), (4, 5), (3, 5), (2, 5)]),
                              [snake_json("b", [(7, 5), (8, 5), (9, 5)])]))
        nxt = step(state, {"a": "right", "b": "left"})
        self.assertEqual([s.id for s in nxt.snakes], ["a"])

    def test_equal_head_to_head_both_die(self):
        state, _ = parse(game(snake_json("a", [(5, 5), (4, 5), (3, 5)]),
                              [snake_json("b", [(7, 5), (8, 5), (9, 5)])]))
        self.assertEqual(step(state, {"a": "right", "b": "left"}).snakes, [])

    def test_eating_grows_and_heals(self):
        state, _ = parse(game(snake_json("a", [(5, 5), (4, 5), (3, 5)], health=10), [], food=[(6, 5)]))
        nxt = step(state, {"a": "right"})
        me = nxt.get("a")
        self.assertEqual((me.health, len(me.body)), (100, 4))

    def test_moving_into_own_tail_is_safe(self):
        state, _ = parse(game(snake_json("a", [(5, 5), (5, 6), (4, 6), (4, 5)]), []))
        self.assertEqual(len(step(state, {"a": "left"}).snakes), 1)


class DecisionTest(unittest.TestCase):
    def test_avoids_wall(self):
        me = snake_json("me", [(0, 5), (1, 5), (2, 5)])
        self.assertIn(best(game(me, [])), ("up", "down"))

    def test_avoids_head_to_head_with_longer_snake(self):
        me = snake_json("me", [(5, 5), (4, 5), (3, 5)])
        big = snake_json("big", [(7, 5), (8, 5), (9, 5), (9, 4), (9, 3)])
        self.assertNotEqual(best(game(me, [big])), "right")

    def test_avoids_dead_end_pocket(self):
        # Moving up leads into a 1-cell pocket enclosed by our own body.
        me = snake_json("me", [(2, 1), (3, 1), (3, 2), (3, 3), (2, 3), (1, 3), (1, 2), (0, 2), (0, 3), (0, 4)])
        self.assertNotEqual(best(game(me, [])), "up")

    def test_goes_for_food_when_starving(self):
        me = snake_json("me", [(5, 5), (5, 4), (5, 3)], health=3)
        self.assertEqual(best(game(me, [], food=[(7, 5)])), "right")

    def test_attacks_shorter_snake_in_corridor(self):
        # Shorter enemy is one step from our head-to-head square; we are longer.
        me = snake_json("me", [(5, 5), (4, 5), (3, 5), (2, 5), (1, 5)])
        small = snake_json("small", [(7, 5), (8, 5), (9, 5)])
        self.assertIn(best(game(me, [small])), ("right", "up", "down"))

    def test_sees_third_nearby_snake(self):
        # Two short snakes plus a long one at head-to-head distance; the long
        # one is listed last, so it is the 3rd nearest. "right" meets it head-on.
        me = snake_json("me", [(5, 5), (5, 4), (5, 3), (5, 2)])
        s1 = snake_json("s1", [(3, 5), (2, 5), (1, 5)])
        s2 = snake_json("s2", [(5, 7), (5, 8), (5, 9)])
        big = snake_json("big", [(7, 5), (8, 5), (9, 5), (9, 4), (9, 3), (9, 2)])
        for others in ([s1, s2, big], [big, s1, s2], [s2, big, s1]):
            self.assertNotEqual(best(game(me, others)), "right")

    def test_returns_safe_fallback_on_broken_request(self):
        gs = game(snake_json("me", [(0, 5), (1, 5), (2, 5)]), [])
        gs["you"] = snake_json("ghost", [(0, 5), (1, 5), (2, 5)])  # "you" not on the board
        self.assertIn(choose_move(gs, budget_ms=50, verbose=False)["move"], ("up", "down"))


if __name__ == "__main__":
    unittest.main()


class BreakTieTest(unittest.TestCase):
    def test_prefers_food_among_equal_scores(self):
        from snake.brain import break_tie
        from snake.game import parse
        gs = game(snake_json("me", [(5, 5), (5, 4), (5, 3)]),
                  [snake_json("a", [(0, 0), (0, 1), (0, 2)]), snake_json("b", [(10, 10), (10, 9), (10, 8)])],
                  food=[(8, 5)])
        state, me = parse(gs)
        self.assertEqual(break_tie(state, me, "left", {"left": -5.0, "right": -5.0, "up": -9.0}), "right")
        self.assertEqual(break_tie(state, me, "left", {"left": -5.0, "right": -7.0}), "left")
