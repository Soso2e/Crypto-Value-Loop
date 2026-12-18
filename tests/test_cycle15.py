"""Cycle #15: CSCV/PBO mechanics (dominant, noise, ties, validation)."""
import unittest

from cvl.cycle15 import cscv, sharpe_from_sums


class TestSharpeFromSums(unittest.TestCase):
    def test_matches_direct(self):
        r = [0.01, -0.02, 0.03, 0.0]
        got = sharpe_from_sums(len(r), sum(r), sum(x * x for x in r))
        mean = sum(r) / len(r)
        var = sum((x - mean) ** 2 for x in r) / len(r)
        self.assertAlmostEqual(got, mean / var ** 0.5)

    def test_degenerate(self):
        self.assertEqual(sharpe_from_sums(1, 0.1, 0.01), 0.0)
        self.assertEqual(sharpe_from_sums(4, 0.0, 0.0), 0.0)


class TestCscv(unittest.TestCase):
    def test_dominant_config_pbo_zero(self):
        # A earns steadily, B/C alternate around zero: A is IS-best
        # and OOS-best in every split.
        days = 160
        a = [0.002 if i % 2 else 0.001 for i in range(days)]
        b = [0.01 if i % 2 else -0.01 for i in range(days)]
        c = [-0.01 if i % 2 else 0.01 for i in range(days)]
        r = cscv({"A": a, "B": b, "C": c}, blocks=8)
        self.assertEqual(r["splits"], 70)
        self.assertEqual(r["pbo"], 0.0)
        self.assertEqual(r["is_best_frequency"]["A"], 1.0)
        self.assertGreater(r["median_oos_sharpe_ann"], 0)
        self.assertAlmostEqual(r["mean_omega"], 3 / 4)

    def test_identical_configs_rank_at_median(self):
        # All tied: mean rank = (N+1)/2, omega = 0.5, counts overfit.
        r = cscv({"A": [0.001, -0.001] * 40,
                  "B": [0.001, -0.001] * 40}, blocks=4)
        self.assertEqual(r["pbo"], 1.0)
        self.assertAlmostEqual(r["mean_omega"], 0.5)

    def test_validation(self):
        with self.assertRaises(ValueError):
            cscv({"A": [0.0] * 10, "B": [0.0] * 9}, blocks=4)
        with self.assertRaises(ValueError):
            cscv({"A": [0.0] * 10}, blocks=3)


if __name__ == "__main__":
    unittest.main()
