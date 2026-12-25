"""Cycle #23: cap split mechanics + verdict logic."""
import unittest

from cvl.cycle23 import evaluate_b15m, evaluate_blocked, split_cap


def _t(entry, exit_, pnl, symbol="BTCUSDT", interval="15m"):
    return {"entry_time": entry, "exit_time": exit_, "net_pnl": pnl,
            "symbol": symbol, "interval": interval}


class TestSplitCap(unittest.TestCase):
    def test_blocked_are_the_overflow(self):
        trades = [_t(0, 100, 10.0, "A"), _t(0, 100, 10.0, "B"),
                  _t(0, 100, -5.0, "C"), _t(50, 150, -7.0, "D"),
                  _t(200, 300, 3.0, "E")]
        accepted, blocked = split_cap(trades, 3)
        self.assertEqual([t["symbol"] for t in blocked], ["D"])
        self.assertEqual(len(accepted), 4)
        self.assertEqual(len(accepted) + len(blocked), len(trades))

    def test_no_blocking_under_cap(self):
        trades = [_t(0, 100, 1.0, "A"), _t(200, 300, 1.0, "B")]
        accepted, blocked = split_cap(trades, 3)
        self.assertEqual(blocked, [])
        self.assertEqual(len(accepted), 2)


def _s(pnl, exp, trades=100):
    return {"net_pnl": pnl, "expectancy": exp, "trades": trades}


class TestVerdicts(unittest.TestCase):
    def test_blocked_requires_all_four(self):
        accepted = {"train": _s(-100.0, -5.0), "test": _s(-100.0, -5.0)}
        blocked = {"train": _s(-50.0, -9.0), "test": _s(-50.0, -9.0)}
        v = evaluate_blocked(accepted, blocked)
        self.assertTrue(v["blocked_are_worse"])
        self.assertFalse(v["live_change_today"])
        blocked["test"] = _s(10.0, -9.0)  # net not negative
        self.assertFalse(
            evaluate_blocked(accepted, blocked)["blocked_are_worse"])

    def test_b15m_requires_all_five(self):
        baseline = {"train": _s(-1000.0, -6.0), "test": _s(-1000.0, -6.0)}
        variant = {"train": _s(-600.0, -4.0, 80),
                   "test": _s(-600.0, -4.0, 80)}
        self.assertTrue(evaluate_b15m(baseline, variant)["adopt"])
        variant["train"] = _s(-1200.0, -4.0, 80)  # train net worse
        v = evaluate_b15m(baseline, variant)
        self.assertFalse(v["adopt"])
        self.assertFalse(v["checks"]["train_pnl_improves"])
        variant["train"] = _s(-600.0, -4.0, 80)
        variant["test"] = _s(-600.0, -4.0, 40)  # trades < half
        self.assertFalse(evaluate_b15m(baseline, variant)["adopt"])


if __name__ == "__main__":
    unittest.main()
