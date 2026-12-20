"""Cycle #17: F margin-management policy mechanics."""
import unittest

from cvl.cycle17 import simulate


def bars(*pairs):
    """(high, close) pairs -> forward bars, entry close 100."""
    return [(i, h, c) for i, (h, c) in enumerate(pairs)]


class TestBaseline(unittest.TestCase):
    def test_liquidates_at_plus50(self):
        r = simulate(100.0, bars((140.0, 140.0), (151.0, 151.0)),
                     "baseline")
        self.assertTrue(r["liquidated"])
        self.assertEqual(r["liq_day"], 2)
        self.assertEqual(r["remaining_qty"], 0.0)

    def test_survives_below_level(self):
        r = simulate(100.0, bars((149.0, 149.0), (120.0, 120.0)),
                     "baseline")
        self.assertFalse(r["liquidated"])
        self.assertEqual(r["remaining_qty"], 1.0)


class TestTopupWarn(unittest.TestCase):
    def test_topup_restores_and_survives_further_rise(self):
        # close 140 triggers top-up; then +40% more (196) triggers
        # again; liquidation level after first reset is 210.
        r = simulate(100.0, bars((140.0, 140.0), (196.0, 196.0),
                                 (200.0, 200.0)), "topup_warn")
        self.assertFalse(r["liquidated"])
        self.assertEqual(r["actions"], 2)
        self.assertEqual(r["remaining_qty"], 1.0)
        # first top-up: target 0.5*1.4=0.7, remaining 0.1 -> +0.6
        self.assertGreater(r["topup_total"], 0.6)

    def test_gap_jump_liquidates_before_close_action(self):
        # high crosses +50% intraday while close is only +45%:
        # liquidation is checked before the close action.
        r = simulate(100.0, bars((155.0, 145.0)), "topup_warn")
        self.assertTrue(r["liquidated"])
        self.assertEqual(r["actions"], 0)


class TestRebalance(unittest.TestCase):
    def test_warn_trim_shrinks_carry_without_external_cash(self):
        r = simulate(100.0, bars((140.0, 140.0), (140.0, 140.0)),
                     "rebalance_warn")
        self.assertFalse(r["liquidated"])
        self.assertEqual(r["actions"], 1)
        self.assertEqual(r["topup_total"], 0.0)
        # remaining margin 0.1 (minus fee) / (0.5*1.4) ~= 0.142
        self.assertAlmostEqual(r["remaining_qty"], 0.142, places=2)

    def test_early_trim_keeps_more_carry(self):
        path = bars((120.0, 120.0), (120.0, 120.0))
        early = simulate(100.0, path, "rebalance_early")
        warn = simulate(100.0, path, "rebalance_warn")
        self.assertEqual(early["actions"], 1)
        self.assertEqual(warn["actions"], 0)
        # remaining margin 0.3 (minus fee) / (0.5*1.2) ~= 0.499
        self.assertAlmostEqual(early["remaining_qty"], 0.499, places=2)

    def test_early_survives_jump_that_kills_warn_policy(self):
        # +20% close (early trims), next day high 155: early liq
        # level is 1.5*120=180, warn policy never acted, liq at 150.
        path = bars((120.0, 120.0), (155.0, 155.0))
        self.assertFalse(simulate(100.0, path,
                                  "rebalance_early")["liquidated"])
        self.assertTrue(simulate(100.0, path,
                                 "rebalance_warn")["liquidated"])


if __name__ == "__main__":
    unittest.main()
