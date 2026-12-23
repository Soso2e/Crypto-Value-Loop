"""Cycle #21: A cap / liquidity-gate counterfactual mechanics."""
import tempfile
import unittest
from pathlib import Path

from cvl import db as dbmod, runner
from cvl.cycle21 import evaluate, liquidity_off_cfg
from tests.test_runner import NOW, breakout_candles, make_cfg


def _s(net, exp, trades):
    return {"net_pnl": net, "expectancy": exp, "trades": trades}


class TestLiquidityOffCfg(unittest.TestCase):
    def test_only_liquidity_threshold_disabled(self):
        cfg = {"risk": {"min_avg_quote_volume": 1_000_000.0,
                        "max_slippage_pct": 0.019}}
        out = liquidity_off_cfg(cfg)
        self.assertEqual(out["risk"]["min_avg_quote_volume"], 0.0)
        self.assertEqual(out["risk"]["max_slippage_pct"], 0.019)
        # original untouched (deep copy)
        self.assertEqual(cfg["risk"]["min_avg_quote_volume"], 1_000_000.0)


class TestEvaluate(unittest.TestCase):
    def setUp(self):
        self.base = {"train": _s(-100.0, -10.0, 10),
                     "test": _s(-200.0, -10.0, 20)}

    def test_cap_adopt_requires_all_four(self):
        capped = {"train": _s(-50.0, -5.0, 10),
                  "test": _s(-80.0, -8.0, 10)}
        v = evaluate(self.base, capped, self.base)
        self.assertTrue(v["cap"]["adopt"])

    def test_cap_rejected_when_train_expectancy_worsens(self):
        capped = {"train": _s(-60.0, -12.0, 5),
                  "test": _s(-80.0, -8.0, 10)}
        v = evaluate(self.base, capped, self.base)
        self.assertFalse(v["cap"]["adopt"])
        self.assertFalse(v["cap"]["checks"]["train_expectancy_improves"])

    def test_gate_off_pass_never_changes_live_today(self):
        gate_off = {"train": _s(-50.0, -5.0, 10),
                    "test": _s(-100.0, -5.0, 20)}
        v = evaluate(self.base, self.base, gate_off)
        self.assertTrue(v["liquidity_gate_off"]["passes"])
        self.assertFalse(v["liquidity_gate_off"]["live_change_today"])

    def test_gate_off_fails_on_any_half(self):
        gate_off = {"train": _s(-150.0, -15.0, 10),
                    "test": _s(-100.0, -5.0, 20)}
        v = evaluate(self.base, self.base, gate_off)
        self.assertFalse(v["liquidity_gate_off"]["passes"])


class TestRunnerConcurrentCap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = make_cfg(self.tmp.name)
        self.conn = dbmod.connect(Path(self.tmp.name) / "test.db")
        dbmod.upsert_candles(self.conn, breakout_candles())

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_cap_helper_defaults_uncapped(self):
        rc = runner._runner_cfg(self.cfg)
        self.assertIsNone(
            runner.strategy_max_concurrent(rc, "A_momentum_breakout"))
        self.cfg["runner"]["strategy_max_concurrent"] = {
            "A_momentum_breakout": 3}
        rc = runner._runner_cfg(self.cfg)
        self.assertEqual(
            runner.strategy_max_concurrent(rc, "A_momentum_breakout"), 3)
        self.assertIsNone(
            runner.strategy_max_concurrent(rc, "B_mean_reversion"))

    def test_entry_rejected_when_cap_reached(self):
        self.cfg["runner"]["strategy_max_concurrent"] = {
            "A_momentum_breakout": 1}
        runner.ensure_account(self.conn, "A_momentum_breakout",
                              "live-v2", 10000.0, NOW)
        # One open position on another symbol (no candles -> stays open),
        # ledger-consistent balance.
        self.conn.execute(
            "INSERT INTO paper_positions (strategy, version, symbol,"
            " interval, status, entry_candle_time, entry_time, entry_price,"
            " qty, notional, fee_in, entry_volume) VALUES"
            " ('A_momentum_breakout','live-v2','OTHERUSDT','1h','open',"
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
            " AND reason LIKE '%concurrent_cap%'").fetchone()[0]
        self.assertEqual(n, 1)
        open_n = self.conn.execute(
            "SELECT COUNT(*) FROM paper_positions"
            " WHERE strategy='A_momentum_breakout' AND status='open'"
        ).fetchone()[0]
        self.assertEqual(open_n, 1)


if __name__ == "__main__":
    unittest.main()
