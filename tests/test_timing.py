import unittest
import uuid

from snake import timing


def state(game_id, turn, latency, timeout=500):
    return {
        "game": {"id": game_id, "timeout": timeout},
        "turn": turn,
        "you": {"id": "me", "latency": str(latency)},
    }


class TimingTest(unittest.TestCase):
    def run_turns(self, latencies, compute=None):
        gid = str(uuid.uuid4())
        budgets = []
        for turn, lat in enumerate(latencies):
            gs = state(gid, turn, lat)
            budget, _ = timing.plan_budget(gs)
            budgets.append(budget)
            timing.record_compute(gs, compute if compute is not None else budget)
        timing.forget(state(gid, 0, 0))
        return budgets

    def test_first_turn_is_conservative(self):
        budget = self.run_turns([0])[0]
        self.assertLessEqual(budget + timing.DEFAULT_OVERHEAD_MS, 500 - timing.SAFETY_MS)

    def test_fast_network_allows_full_budget(self):
        budgets = self.run_turns([0] + [200 + 50] * 6, compute=200)
        self.assertEqual(budgets[-1], timing.MAX_THINK_MS)

    def test_slow_network_shrinks_budget_below_timeout(self):
        budgets = self.run_turns([0] + [150 + 330] * 6, compute=150)
        self.assertLessEqual(budgets[-1] + 330, 500 - timing.SAFETY_MS)
        self.assertGreaterEqual(budgets[-1], timing.MIN_THINK_MS)

    def test_timeout_sample_forces_minimum(self):
        budgets = self.run_turns([0, 0, 0, 0], compute=100)
        self.assertLessEqual(budgets[-1] + timing.TIMEOUT_OVERHEAD_MS, 500 - timing.SAFETY_MS)


if __name__ == "__main__":
    unittest.main()
