"""The C engine must play exactly like the Python search (same scores, same move)."""
import threading
import time
import unittest

from snake import cengine
from snake.evaluate import Weights as ProdWeights, evaluate
from snake.game import parse
from snake.search import Searcher

from tests.test_brain import game, snake_json

# Python has no value table, so exact parity is checked with it off.
Weights = type("NoTT", (ProdWeights,), {"tt": 0})

POSITIONS = [
    game(snake_json("me", [(5, 5), (5, 4), (5, 3), (4, 3)]),
         [snake_json("a", [(7, 5), (8, 5), (9, 5), (9, 6), (9, 7)])], food=[(3, 3), (6, 8)]),
    game(snake_json("me", [(1, 1), (1, 2), (1, 3)], health=30),
         [snake_json("a", [(3, 1), (4, 1), (5, 1), (6, 1)]),
          snake_json("b", [(8, 8), (8, 9), (8, 10)]),
          snake_json("c", [(2, 6), (2, 7), (3, 7), (4, 7), (5, 7)])], food=[(0, 0), (5, 5), (9, 2)]),
    game(snake_json("me", [(10, 5), (9, 5), (8, 5), (7, 5), (7, 5)]),
         [snake_json("a", [(10, 7), (10, 8), (9, 8), (8, 8)]),
          snake_json("b", [(6, 3), (6, 2), (6, 1)])], food=[(10, 0)]),
]


@unittest.skipUnless(cengine.available(), "C engine not available")
class EngineMatchesPythonTest(unittest.TestCase):
    def test_evaluate_matches(self):
        for gs in POSITIONS:
            for s in gs["board"]["snakes"]:
                state, _ = parse(gs)
                py = evaluate(state, s["id"], frozenset(), Weights)
                c = cengine.evaluate(state, s["id"], frozenset(), Weights)
                self.assertAlmostEqual(py, c, places=6)

    def test_search_matches(self):
        for gs in POSITIONS:
            state, me = parse(gs)
            for depth in (1, 2, 3, 4):
                s = Searcher(state, me, deadline=time.perf_counter() + 60, max_depth=depth)
                move = s.best_move()
                c_move, _, _, c_scores = cengine.search(state, me, frozenset(), Weights, 60.0, max_depth=depth)
                self.assertEqual(move, c_move)
                self.assertEqual(set(s.root_scores), set(c_scores))
                for m, v in s.root_scores.items():
                    self.assertAlmostEqual(v, c_scores[m], places=6)

    def test_threads_get_independent_engines(self):
        state, me = parse(POSITIONS[1])
        expected = cengine.search(state, me, frozenset(), Weights, 60.0, max_depth=4)
        results = []

        def run():
            results.append(cengine.search(state, me, frozenset(), Weights, 60.0, max_depth=4))

        threads = [threading.Thread(target=run) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for r in results:
            self.assertEqual(r[0], expected[0])
            self.assertEqual(r[3], expected[3])



TRIAL_WEIGHTS = type("TrialWeights", (Weights,), {
    "squeeze": 30.0, "center_pull": 15.0, "center_nofood": 10.0, "edge_multi": 40.0,
    "self_squeeze": 50.0, "food_always": 4.0,
})


@unittest.skipUnless(cengine.available(), "C engine not available")
class TrialWeightsMatchTest(unittest.TestCase):
    """Weights that are off in production must still match between C and Python."""

    def test_evaluate_and_search_match(self):
        for gs in POSITIONS:
            for s in gs["board"]["snakes"]:
                state, _ = parse(gs)
                self.assertAlmostEqual(evaluate(state, s["id"], frozenset(), TRIAL_WEIGHTS),
                                       cengine.evaluate(state, s["id"], frozenset(), TRIAL_WEIGHTS), places=6)
            state, me = parse(gs)
            for depth in (1, 2, 3):
                s = Searcher(state, me, deadline=time.perf_counter() + 60, max_depth=depth, weights=TRIAL_WEIGHTS)
                move = s.best_move()
                c_move, _, _, c_scores = cengine.search(state, me, frozenset(), TRIAL_WEIGHTS, 60.0, max_depth=depth)
                self.assertEqual(move, c_move)
                for m, v in s.root_scores.items():
                    self.assertAlmostEqual(v, c_scores[m], places=6)


@unittest.skipUnless(cengine.available(), "C engine not available")
class ValueTableTest(unittest.TestCase):
    """The value table only saves work: same move and same best score at fixed depth."""

    def test_same_result_with_table(self):
        on = type("TT", (ProdWeights,), {"tt": 1})
        for gs in POSITIONS:
            state, me = parse(gs)
            for depth in (2, 4, 6):
                off_r = cengine.search(state, me, frozenset(), Weights, 60.0, max_depth=depth)
                on_r = cengine.search(state, me, frozenset(), on, 60.0, max_depth=depth)
                self.assertEqual(off_r[0], on_r[0])
                self.assertAlmostEqual(max(off_r[3].values()), max(on_r[3].values()), places=6)


if __name__ == "__main__":
    unittest.main()
