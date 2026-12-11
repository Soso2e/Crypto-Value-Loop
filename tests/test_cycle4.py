"""Cycle #4: D daily trend signal/sizing + runner integration."""
import math
import tempfile
import unittest
from pathlib import Path

from cvl import db as dbmod, runner
from cvl.models import Candle
from cvl.strategies import DailyTrendMomentum

D_MS = 24 * 3600000
NOW = 1_700_000_000_000


def daily_candles(closes, symbol="TESTUSDT", quote_volume=100_000_000.0):
    base = NOW - len(closes) * D_MS
    return [Candle(symbol, "1d", base + i * D_MS, c, c * 1.01, c * 0.99, c,
                   1000.0, base + (i + 1) * D_MS - 1, quote_volume, 100)
            for i, c in enumerate(closes)]


class TestDailyTrendSignal(unittest.TestCase):
    def setUp(self):
        self.d = DailyTrendMomentum()
        self.params = dict(self.d.default_params)

    def test_entry_above_threshold_exit_below(self):
        # flat 100 for 28 days, then +5% -> trailing 28d return > +1%
        closes = [100.0] * 29 + [105.0]
        candles = daily_candles(closes)
        i = len(candles) - 1
        self.assertTrue(self.d.entry_signal(candles, i, self.params))
        self.assertFalse(self.d.signal_exit(candles, i, self.params, 0))
        # -5% instead -> exit territory, no entry (hysteresis band)
        closes2 = [100.0] * 29 + [95.0]
        candles2 = daily_candles(closes2)
        self.assertFalse(self.d.entry_signal(candles2, i, self.params))
        self.assertTrue(self.d.signal_exit(candles2, i, self.params, 0))
        # inside the band (+0.5%): neither entry nor exit
        closes3 = [100.0] * 29 + [100.5]
        candles3 = daily_candles(closes3)
        self.assertFalse(self.d.entry_signal(candles3, i, self.params))
        self.assertFalse(self.d.signal_exit(candles3, i, self.params, 0))

    def test_warmup_no_signal(self):
        candles = daily_candles([100.0 + i for i in range(20)])
        self.assertFalse(self.d.entry_signal(
            candles, len(candles) - 1, self.params))

    def test_prefix_only_future_mutation(self):
        closes = [100.0 * (1.01 ** i) for i in range(60)]
        candles = daily_candles(closes)
        i = 40
        before = (self.d.entry_signal(candles, i, self.params),
                  self.d.sizing_fraction(candles, i, self.params))
        mutated = list(candles)
        for j in range(i + 1, len(mutated)):
            c = mutated[j]
            mutated[j] = Candle(c.symbol, c.interval, c.open_time, 1.0, 1.0,
                                1.0, 1.0, c.volume, c.close_time,
                                c.quote_volume, c.trades)
        after = (self.d.entry_signal(mutated, i, self.params),
                 self.d.sizing_fraction(mutated, i, self.params))
        self.assertEqual(before, after)


class TestVolTargetSizing(unittest.TestCase):
    def setUp(self):
        self.d = DailyTrendMomentum()
        self.params = dict(self.d.default_params)

    def _closes(self, daily_move, n=40):
        closes, price = [], 100.0
        for i in range(n):
            price *= (1 + daily_move) if i % 2 == 0 else (1 - daily_move)
            closes.append(price)
        return closes

    def test_fraction_capped_and_vol_responsive(self):
        calm = daily_candles(self._closes(0.001))    # ~1.9% ann vol
        wild = daily_candles(self._closes(0.05))     # ~95% ann vol
        i = len(calm) - 1
        f_calm = self.d.sizing_fraction(calm, i, self.params)
        f_wild = self.d.sizing_fraction(wild, i, self.params)
        self.assertEqual(f_calm, self.params["max_fraction"])  # capped
        self.assertGreater(f_wild, 0.0)
        # 40% target / ~95% realised vol ~= 0.42 -> still capped at 0.25;
        # use even wilder moves to see the uncapped region
        wilder = daily_candles(self._closes(0.10))
        f_wilder = self.d.sizing_fraction(wilder, i, self.params)
        self.assertLess(f_wilder, 0.25)
        self.assertAlmostEqual(
            f_wilder, 0.40 / (0.10 * math.sqrt(365)), delta=0.03)


class TestRunnerIntegrationD(unittest.TestCase):
    def test_d_account_created_and_trades_daily_only(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = {
            "_project_root": tmp.name,
            "symbols": ["TESTUSDT"], "intervals": ["1h"],
            "risk": {"max_position_fraction": 0.25,
                     "max_slippage_pct": 0.019, "max_volatility_pct": 0.12,
                     "min_avg_quote_volume": 1.0,
                     "risk_fraction_per_trade": 0.02,
                     "volatility_lookback": 24},
            "backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                         "max_hold_bars": {"1h": 48, "15m": 96, "1d": 365}},
            "paper": {"initial_balance_usdt": 10000.0},
            "runner": {"gate_version": "v2",
                       "initial_balance_usdt": 10000.0,
                       "daily_loss_limit_pct": 0.03,
                       "max_drawdown_pct": 0.10,
                       "killswitch_file": "KILLSWITCH",
                       "max_consecutive_collect_failures": 3,
                       "stale_multiplier": 100000,
                       "strategy_versions": {"D_daily_trend": "live-d1"}},
        }
        conn = dbmod.connect(Path(tmp.name) / "test.db")
        # 80 daily bars in a steady uptrend: 28d return >> +1%
        closes = [100.0 * (1.01 ** i) for i in range(80)]
        dbmod.upsert_candles(conn, daily_candles(closes))
        s = runner.run_once(conn, cfg, do_collect=False, now_ms=NOW)
        self.assertEqual(s["versions"]["D_daily_trend"], "live-d1")
        acct = conn.execute(
            "SELECT balance, halted FROM paper_accounts"
            " WHERE strategy='D_daily_trend' AND version='live-d1'"
        ).fetchone()
        self.assertIsNotNone(acct)
        pos = conn.execute(
            "SELECT symbol, interval, notional FROM paper_positions"
            " WHERE strategy='D_daily_trend' AND status='open'").fetchall()
        self.assertEqual(len(pos), 1)
        self.assertEqual(pos[0]["interval"], "1d")
        # vol-targeted size never exceeds max_fraction of the account
        self.assertLessEqual(pos[0]["notional"], 0.25 * 10000.0)
        # idempotent rerun on the same daily candle
        runner.run_once(conn, cfg, do_collect=False, now_ms=NOW)
        n = conn.execute(
            "SELECT COUNT(*) FROM paper_positions"
            " WHERE strategy='D_daily_trend'").fetchone()[0]
        self.assertEqual(n, 1)
        conn.close()


if __name__ == "__main__":
    unittest.main()
