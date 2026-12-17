"""Cycle #14: F basis-mark mechanics (sign, fees, idle symbols)."""
import unittest

from cvl.cycle10 import SYMBOLS
from cvl.cycle14 import DAY_MS, funding_by_day, run_segment

NOTIONAL = 10_000 / 1.5 / 6


def premium_all(bars):
    return {s: list(bars) for s in SYMBOLS}


class TestFundingByDay(unittest.TestCase):
    def test_aggregates_by_utc_day(self):
        s = [(0, 0.0001), (8 * 3600_000, 0.0002), (DAY_MS, -0.0001)]
        self.assertEqual(funding_by_day(s), {0: 0.00030000000000000003,
                                             DAY_MS: -0.0001})


class TestBasisMark(unittest.TestCase):
    def test_rising_premium_hurts_short_perp(self):
        # premium 0 -> +1% on day 1, flat day 2; no funding.
        bars = [(0, 0.0, 0.01), (DAY_MS, 0.01, 0.01)]
        r = run_segment(premium_all(bars), {}, 0, 2 * DAY_MS)
        # basis = -notional*0.01 per symbol x6; fees 0.3% round trip x6
        self.assertAlmostEqual(r["basis_pnl"], -NOTIONAL * 0.01 * 6, places=2)
        self.assertAlmostEqual(r["fees_paid"], NOTIONAL * 0.003 * 6, places=2)
        self.assertAlmostEqual(r["net_pnl"],
                               r["basis_pnl"] - r["fees_paid"], places=2)

    def test_falling_premium_helps_and_funding_only_ignores_basis(self):
        bars = [(0, 0.01, 0.0)]
        fund = {s: {0: 0.0003} for s in SYMBOLS}
        incl = run_segment(premium_all(bars), fund, 0, DAY_MS, True)
        excl = run_segment(premium_all(bars), fund, 0, DAY_MS, False)
        self.assertGreater(incl["basis_pnl"], 0)
        self.assertEqual(excl["basis_pnl"], 0.0)
        self.assertAlmostEqual(excl["funding_collected"],
                               NOTIONAL * 0.0003 * 6, places=2)
        self.assertGreater(incl["net_pnl"], excl["net_pnl"])

    def test_symbol_without_premium_data_is_idle(self):
        prem = {SYMBOLS[0]: [(0, 0.0, 0.0)]}
        fund = {s: {0: 0.001} for s in SYMBOLS}
        r = run_segment(prem, fund, 0, DAY_MS)
        self.assertEqual(r["symbols_entered"], 1)
        self.assertAlmostEqual(r["funding_collected"],
                               NOTIONAL * 0.001, places=2)

    def test_segment_window_excludes_outside_days(self):
        bars = [(0, 0.0, 0.05), (DAY_MS, 0.05, 0.05)]
        r = run_segment(premium_all(bars), {}, DAY_MS, 2 * DAY_MS)
        self.assertEqual(r["days"], 1)
        self.assertEqual(r["basis_pnl"], 0.0)  # entry at open=close


if __name__ == "__main__":
    unittest.main()
