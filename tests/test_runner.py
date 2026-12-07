import tempfile
import unittest
from pathlib import Path

from cvl import db as dbmod, risk, runner
from cvl.models import Candle, SignalCandidate

H = 3600000
NOW = 1_700_000_000_000  # fixed "now" (2023-11-14), candles end before it


def make_cfg(root: str) -> dict:
    return {
        "_project_root": root,
        "symbols": ["TESTUSDT"], "intervals": ["1h"],
        "risk": {"max_position_fraction": 0.25, "max_slippage_pct": 0.019,
                 "max_volatility_pct": 0.12, "min_avg_quote_volume": 1.0,
                 "risk_fraction_per_trade": 0.02, "volatility_lookback": 24},
        "backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                     "max_hold_bars": {"1h": 48, "15m": 96}},
        "paper": {"initial_balance_usdt": 10000.0},
        "runner": {"gate_version": "v2", "initial_balance_usdt": 10000.0,
                   "daily_loss_limit_pct": 0.03, "max_drawdown_pct": 0.10,
                   "killswitch_file": "KILLSWITCH",
                   "max_consecutive_collect_failures": 3,
                   "stale_multiplier": 100000},  # never stale in tests
    }


def breakout_candles(n=80):
    out = []
    base = NOW - n * H
    for i in range(n):
        out.append(Candle("TESTUSDT", "1h", base + i * H, 100.0, 100.5, 99.5,
                          100.0, 1000.0, base + i * H + H - 1, 5_000_000.0, 100))
    last = out[-1]
    out[-1] = Candle("TESTUSDT", "1h", last.open_time, 100.0, 106.0, 99.5,
                     105.0, 5000.0, last.close_time, 5_000_000.0, 100)
    return out


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = make_cfg(self.tmp.name)
        self.conn = dbmod.connect(Path(self.tmp.name) / "test.db")
        dbmod.upsert_candles(self.conn, breakout_candles())

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def positions(self, strategy="A_momentum_breakout"):
        return self.conn.execute(
            "SELECT * FROM paper_positions WHERE strategy=?",
            (strategy,)).fetchall()


class TestRunnerIdempotency(RunnerCase):
    def test_run_once_opens_position_and_rerun_is_idempotent(self):
        s1 = runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        self.assertGreaterEqual(s1["entries"], 1)
        n1 = len(self.positions())
        self.assertGreaterEqual(n1, 1)
        s2 = runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        # same candle: no second position for strategy A, entries not repeated
        self.assertEqual(len(self.positions()), n1)
        rows = self.conn.execute(
            "SELECT COUNT(*) FROM paper_positions WHERE strategy="
            "'A_momentum_breakout'").fetchone()[0]
        self.assertEqual(rows, 1)
        self.assertEqual(s2["cycles_total"], 2)

    def test_every_cycle_is_audited(self):
        runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        n = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE event_type='runner_cycle'"
        ).fetchone()[0]
        self.assertEqual(n, 1)


class TestKillSwitch(RunnerCase):
    def test_killswitch_blocks_new_entries(self):
        (Path(self.tmp.name) / "KILLSWITCH").write_text("stop", encoding="utf-8")
        s = runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        self.assertTrue(s["killswitch"])
        self.assertEqual(s["entries"], 0)
        self.assertEqual(len(self.positions()), 0)
        n = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE event_type='killswitch'"
        ).fetchone()[0]
        self.assertGreaterEqual(n, 1)


class TestLossLimitHalt(RunnerCase):
    def test_daily_loss_limit_halts_strategy(self):
        # Pre-seed an account that already lost 10% today (> 3% limit).
        acct = runner.ensure_account(self.conn, "A_momentum_breakout",
                                     "live-v2", 10000.0, NOW)
        self.conn.execute(
            "UPDATE paper_accounts SET balance=9000, day_start_balance=10000"
            " WHERE strategy='A_momentum_breakout'")
        self.conn.commit()
        s = runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        self.assertIn("A_momentum_breakout", s["halted"])
        row = self.conn.execute(
            "SELECT halted, halt_reason FROM paper_accounts"
            " WHERE strategy='A_momentum_breakout'").fetchone()
        self.assertEqual(row[0], 1)
        self.assertIn("daily_loss_limit", row[1])
        self.assertEqual(len(self.positions()), 0)  # halted: no new entries

    def test_max_drawdown_halts_strategy(self):
        runner.ensure_account(self.conn, "B_mean_reversion", "live-v2",
                              10000.0, NOW)
        # peak 10000 (set at creation); drop equity via balance, but keep
        # day_start == current equity so only the DD rule can fire.
        self.conn.execute(
            "UPDATE paper_accounts SET balance=8900, day_start_balance=8900"
            " WHERE strategy='B_mean_reversion'")
        self.conn.commit()
        s = runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        self.assertIn("B_mean_reversion", s["halted"])
        row = self.conn.execute(
            "SELECT halt_reason FROM paper_accounts"
            " WHERE strategy='B_mean_reversion'").fetchone()
        self.assertIn("max_drawdown", row[0])


class TestGateV2(unittest.TestCase):
    def _candles(self, interval, avg_qv):
        mins = 15 if interval == "15m" else 60
        step = mins * 60000
        return [Candle("TESTUSDT", interval, i * step, 100.0, 101.0, 99.0,
                       100.0, 1000.0, i * step + 1, avg_qv, 10)
                for i in range(30)]

    def test_v2_normalises_15m_liquidity(self):
        cfg = {"min_avg_quote_volume": 1_000_000, "max_volatility_pct": 0.12,
               "max_slippage_pct": 0.019, "risk_fraction_per_trade": 0.02,
               "max_position_fraction": 0.25, "volatility_lookback": 24}
        cand = SignalCandidate("TESTUSDT", "15m", 0, 100.0, ["x"], {})
        candles = self._candles("15m", 300_000.0)  # 300k/bar = 1.2M/hour
        d1 = risk.evaluate(cand, candles, 10000.0, cfg, gate_version="v1")
        d2 = risk.evaluate(cand, candles, 10000.0, cfg, gate_version="v2")
        self.assertFalse(d1.approved)  # v1: 300k < 1M -> rejected
        self.assertTrue(any("low_liquidity" in r for r in d1.reasons))
        self.assertTrue(d2.approved, d2.reasons)  # v2: hourly 1.2M >= 1M

    def test_v2_unchanged_for_1h(self):
        self.assertAlmostEqual(risk.hourly_volume(500_000.0, "1h"), 500_000.0)
        self.assertAlmostEqual(risk.hourly_volume(250_000.0, "15m"), 1_000_000.0)


if __name__ == "__main__":
    unittest.main()
