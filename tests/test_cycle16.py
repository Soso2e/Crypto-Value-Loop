"""Cycle #16: liquidation-warning cohort mechanics."""
import unittest

from cvl.cycle14 import DAY_MS
from cvl.cycle16 import cohort_outcomes, first_crossing, summarise


class TestFirstCrossing(unittest.TestCase):
    def test_crossing_offsets(self):
        bars = [(0, 110.0), (1, 139.0), (2, 141.0), (3, 151.0)]
        self.assertEqual(first_crossing(100.0, bars, 1.40), 3)
        self.assertEqual(first_crossing(100.0, bars, 1.50), 4)
        self.assertIsNone(first_crossing(100.0, bars, 1.60))

    def test_same_day_warn_and_liq(self):
        bars = [(0, 160.0)]
        self.assertEqual(first_crossing(100.0, bars, 1.40), 1)
        self.assertEqual(first_crossing(100.0, bars, 1.50), 1)


class TestCohorts(unittest.TestCase):
    def _spot(self, highs):
        # entry day close 100, then forward highs; pad to full window
        bars = [(0, 100.0, 100.0)]
        bars += [((i + 1) * DAY_MS, h, h) for i, h in enumerate(highs)]
        last = bars[-1][0]
        while last < 90 * DAY_MS:
            last += DAY_MS
            bars.append((last, 100.0, 100.0))
        return bars

    def test_basis_shifts_warning_earlier(self):
        spot = {s: [] for s in
                ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT",
                 "XRPUSDT", "DOGEUSDT")}
        spot["BTCUSDT"] = self._spot([139.0, 141.0, 151.0])
        premium = {s: {} for s in spot}
        # +2% premium on forward days: 139*1.02=141.78 crosses warn day 1
        premium["BTCUSDT"] = {0: 0.0, DAY_MS: 0.02, 2 * DAY_MS: 0.02,
                              3 * DAY_MS: 0.02}
        cohorts = cohort_outcomes(spot, premium)
        self.assertEqual(len(cohorts), 1)
        c = cohorts[0]
        self.assertEqual(c["spot_warn"], 2)
        self.assertEqual(c["basis_warn"], 1)
        self.assertEqual(c["spot_liq"], 3)

    def test_censored_cohort_excluded(self):
        spot = {s: [] for s in
                ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT",
                 "XRPUSDT", "DOGEUSDT")}
        spot["BTCUSDT"] = [(0, 100.0, 100.0), (DAY_MS, 200.0, 200.0)]
        premium = {s: {} for s in spot}
        premium["BTCUSDT"] = {0: 0.0}
        self.assertEqual(cohort_outcomes(spot, premium), [])


class TestSummarise(unittest.TestCase):
    def test_rates(self):
        cohorts = [
            {"symbol": "BTCUSDT", "entry_time": 0, "spot_warn": 5,
             "spot_liq": 8, "basis_warn": 5, "basis_liq": 8},
            {"symbol": "BTCUSDT", "entry_time": 1, "spot_warn": 3,
             "spot_liq": 3, "basis_warn": 2, "basis_liq": 3},
            {"symbol": "BTCUSDT", "entry_time": 2, "spot_warn": None,
             "spot_liq": None, "basis_warn": None, "basis_liq": None},
            {"symbol": "BTCUSDT", "entry_time": 3, "spot_warn": 10,
             "spot_liq": None, "basis_warn": 10, "basis_liq": None},
        ]
        s = summarise(cohorts)
        self.assertEqual(s["cohorts"], 4)
        self.assertEqual(s["liquidation_rate_pct"], 50.0)
        self.assertEqual(s["warning_lead_ok_pct"], 50.0)
        self.assertEqual(s["basis_warn_day_diff_pct"], round(100 / 3, 3))


if __name__ == "__main__":
    unittest.main()
