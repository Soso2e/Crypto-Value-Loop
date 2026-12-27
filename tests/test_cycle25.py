"""Cycle #25: calendar-aligned window/split mechanics + verdict logic."""
import tempfile
import unittest
from pathlib import Path

from cvl import db as dbmod, runner
from cvl.cycle25 import calendar_window, evaluate_gate_off, split_trades
from tests.test_runner import NOW, breakout_candles, make_cfg


def _t(entry, pnl=0.0):
    return {"entry_time": entry, "exit_time": entry + 10, "net_pnl": pnl,
            "symbol": "BTCUSDT", "interval": "15m"}


class TestCalendarWindow(unittest.TestCase):
    def test_start_is_latest_series_start_split_is_midpoint(self):
        start, split, end = calendar_window([100, 500, 300], 1500)
        self.assertEqual((start, split, end), (500, 1000, 1500))

    def test_split_trades_by_entry_time(self):
        trades = [_t(999), _t(1000), _t(1001)]
        halves = split_trades(trades, 1000)
        self.assertEqual([t["entry_time"] for t in halves["train"]], [999])
        self.assertEqual([t["entry_time"] for t in halves["test"]],
                         [1000, 1001])


def _s(pnl, exp, trades=100):
    return {"net_pnl": pnl, "expectancy": exp, "trades": trades}


class TestGateOffVerdict(unittest.TestCase):
    def test_requires_all_four_and_never_live_today(self):
        baseline = {"train": _s(-1000.0, -6.0), "test": _s(-1000.0, -6.0)}
        variant = {"train": _s(-600.0, -4.0), "test": _s(-600.0, -4.0)}
        v = evaluate_gate_off(baseline, variant)
        self.assertTrue(v["passes"])
        self.assertFalse(v["live_change_today"])
        variant["train"] = _s(-1200.0, -4.0)
        v = evaluate_gate_off(baseline, variant)
        self.assertFalse(v["passes"])
        self.assertFalse(v["checks"]["train_pnl_improves"])


class TestRunnerSameSymbolDedup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = make_cfg(self.tmp.name)
        self.conn = dbmod.connect(Path(self.tmp.name) / "test.db")
        dbmod.upsert_candles(self.conn, breakout_candles())

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_helper_defaults_off(self):
        rc = runner._runner_cfg(self.cfg)
        self.assertFalse(
            runner.strategy_same_symbol_dedup(rc, "B_mean_reversion"))
        self.cfg["runner"]["strategy_same_symbol_dedup"] = {
            "B_mean_reversion": True}
        rc = runner._runner_cfg(self.cfg)
        self.assertTrue(
            runner.strategy_same_symbol_dedup(rc, "B_mean_reversion"))
        self.assertFalse(
            runner.strategy_same_symbol_dedup(rc, "A_momentum_breakout"))

    def test_entry_rejected_when_same_symbol_open_other_interval(self):
        self.cfg["runner"]["strategy_same_symbol_dedup"] = {
            "A_momentum_breakout": True}
        runner.ensure_account(self.conn, "A_momentum_breakout",
                              "live-v2", 10000.0, NOW)
        # Open position on the same symbol, other interval (no 15m
        # candles -> stays open), ledger-consistent balance.
        self.conn.execute(
            "INSERT INTO paper_positions (strategy, version, symbol,"
            " interval, status, entry_candle_time, entry_time, entry_price,"
            " qty, notional, fee_in, entry_volume) VALUES"
            " ('A_momentum_breakout','live-v2','TESTUSDT','15m','open',"
            " 1,1,100.0,10.0,1000.0,1.0,1000.0)")
        self.conn.execute(
            "UPDATE paper_accounts SET balance=8999.0,"
            " day_start_balance=8999.0, peak_balance=8999.0"
            " WHERE strategy='A_momentum_breakout'")
        self.conn.commit()
        runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        a_total = self.conn.execute(
            "SELECT COUNT(*) FROM paper_positions"
            " WHERE strategy='A_momentum_breakout'").fetchone()[0]
        self.assertEqual(a_total, 1)  # only the seeded position
        n = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE event_type='rejected'"
            " AND reason LIKE '%same_symbol_dedup%'").fetchone()[0]
        self.assertEqual(n, 1)


if __name__ == "__main__":
    unittest.main()
