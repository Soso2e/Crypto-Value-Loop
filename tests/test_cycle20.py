"""Cycle #20: E+F 50/50 combination mechanics."""
import unittest

from cvl.cycle20 import (CAPITAL, DAY_MS, carry_daily_curve, combine,
                         correlation, curve_metrics)


class TestCurveMetrics(unittest.TestCase):
    def test_flat_curve(self):
        m = curve_metrics([CAPITAL] * 10)
        self.assertEqual(m["net_pnl"], 0.0)
        self.assertEqual(m["max_drawdown_pct"], 0.0)
        self.assertEqual(m["sharpe_ann"], 0.0)

    def test_drawdown(self):
        m = curve_metrics([10000.0, 12000.0, 9000.0, 11000.0])
        self.assertEqual(m["max_drawdown_pct"], 0.25)
        self.assertEqual(m["net_pnl"], 1000.0)


class TestCorrelation(unittest.TestCase):
    def test_perfect_and_inverse(self):
        self.assertEqual(correlation([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertEqual(correlation([1, 2, 3], [6, 4, 2]), -1.0)

    def test_constant_series_is_none(self):
        self.assertIsNone(correlation([1, 1, 1], [1, 2, 3]))


class TestCarryDailyCurve(unittest.TestCase):
    def test_fees_and_funding_bucketed_by_day(self):
        day0 = 0
        funding = {"BTCUSDT": [(0, 0.001), (DAY_MS, -0.0005)]}
        curve = carry_daily_curve(funding, [day0, DAY_MS])
        notional = CAPITAL / 1.5
        fee_side = 0.0015 * notional
        self.assertAlmostEqual(
            curve[0], CAPITAL - fee_side + 0.001 * notional)
        self.assertAlmostEqual(
            curve[1],
            CAPITAL - 2 * fee_side + 0.0005 * notional)

    def test_out_of_range_settlements_ignored(self):
        funding = {"BTCUSDT": [(5 * DAY_MS, 0.01)]}
        curve = carry_daily_curve(funding, [0, DAY_MS])
        self.assertLess(curve[-1], CAPITAL)  # fees only


class TestCombine(unittest.TestCase):
    def test_dilution_is_half_e_plus_cash(self):
        e = [10000.0, 11000.0, 9000.0]
        f = [10000.0, 10010.0, 10020.0]
        r = combine(e, f)
        # dilution final = 0.5*9000 + 5000 = 9500 -> net -500
        self.assertEqual(r["dilution_E50_cash"]["net_pnl"], -500.0)
        # combo final = 0.5*9000 + 0.5*10020 = 9510 -> net -490
        self.assertEqual(r["combo_50_50"]["net_pnl"], -490.0)


if __name__ == "__main__":
    unittest.main()
