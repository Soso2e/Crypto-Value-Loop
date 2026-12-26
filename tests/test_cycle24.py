"""Cycle #24: same-symbol dedup overlay mechanics + verdict logic."""
import unittest

from cvl.cycle24 import apply_filters, evaluate


def _t(entry, exit_, pnl, symbol="BTCUSDT", interval="15m"):
    return {"entry_time": entry, "exit_time": exit_, "net_pnl": pnl,
            "symbol": symbol, "interval": interval}


class TestApplyFilters(unittest.TestCase):
    def test_dedup_blocks_same_symbol_other_interval(self):
        trades = [_t(0, 100, 10.0, "SOLUSDT", "15m"),
                  _t(50, 150, -7.0, "SOLUSDT", "1h"),
                  _t(50, 150, 3.0, "ETHUSDT", "1h"),
                  _t(100, 200, 1.0, "SOLUSDT", "1h")]
        accepted = apply_filters(trades, dedup=True)
        # SOL 1h at 50 blocked (SOL 15m open); SOL at 100 allowed
        # (previous SOL exit_time == entry_time, no longer open).
        self.assertEqual(len(accepted), 3)
        self.assertNotIn(trades[1], accepted)

    def test_dedup_off_keeps_duplicates(self):
        trades = [_t(0, 100, 10.0, "SOLUSDT", "15m"),
                  _t(50, 150, -7.0, "SOLUSDT", "1h")]
        self.assertEqual(len(apply_filters(trades)), 2)

    def test_cap_and_dedup_simultaneous(self):
        trades = [_t(0, 100, 1.0, "A"), _t(0, 100, 1.0, "B"),
                  _t(0, 100, 1.0, "A", "1h"), _t(0, 100, 1.0, "C"),
                  _t(0, 100, 1.0, "D")]
        accepted = apply_filters(trades, cap=3, dedup=True)
        self.assertEqual([t["symbol"] for t in accepted],
                         ["A", "B", "C"])


def _s(pnl, exp, trades=100):
    return {"net_pnl": pnl, "expectancy": exp, "trades": trades}


class TestVerdict(unittest.TestCase):
    def test_requires_all_five(self):
        baseline = {"train": _s(-1000.0, -6.0), "test": _s(-1000.0, -6.0)}
        variant = {"train": _s(-600.0, -4.0, 80),
                   "test": _s(-600.0, -4.0, 80)}
        self.assertTrue(evaluate(baseline, variant)["adopt"])
        variant["train"] = _s(-1200.0, -4.0, 80)
        v = evaluate(baseline, variant)
        self.assertFalse(v["adopt"])
        self.assertFalse(v["checks"]["train_pnl_improves"])


if __name__ == "__main__":
    unittest.main()
