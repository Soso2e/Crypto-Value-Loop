"""Cycle #9: E drawdown taper + trial ledger / deflated Sharpe tests."""
import tempfile
import unittest
from pathlib import Path

from cvl import db as dbmod, runner
from cvl.cycle5 import run_portfolio
from cvl.cycle9 import (TRIAL_LEDGER, deflated_sharpe,
                        expected_max_sharpe_null, probabilistic_sharpe)
from cvl.models import Candle
from cvl.strategies import MultiHorizonTrend

DAY = 86400000
CFG = {"backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                    "max_hold_bars": {"1d": 365}},
       "risk": {"max_slippage_pct": 0.019,
                "min_avg_quote_volume": 1000000.0,
                "max_volatility_pct": 0.12, "volatility_lookback": 24,
                "risk_fraction_per_trade": 0.02,
                "max_position_fraction": 0.25}}


def _candles(closes, symbol="BTCUSDT", start_ms=0):
    return [Candle(symbol=symbol, interval="1d",
                   open_time=start_ms + i * DAY,
                   close_time=start_ms + (i + 1) * DAY - 1,
                   open=c, high=c, low=c, close=c,
                   volume=1000000.0, quote_volume=c * 1000000.0, trades=1)
            for i, c in enumerate(closes)]


def _rise_fall_rise():
    closes = [100.0]
    for _ in range(60):
        closes.append(closes[-1] * 1.01)    # strong rise: E enters
    for _ in range(12):
        closes.append(closes[-1] * 0.98)    # fall: exit, equity << peak
    for _ in range(40):
        closes.append(closes[-1] * 1.01)    # recovery: re-entry in DD
    return closes


class TestDrawdownTaperPortfolio(unittest.TestCase):
    def setUp(self):
        self.strat = MultiHorizonTrend()
        # Oversized position so the synthetic fall moves account
        # equity >5% below its peak (at E's live 20% cap it would not).
        self.base = dict(self.strat.default_params, max_fraction=0.9,
                         target_ann_vol=2.0)
        self.taper = dict(self.base, dd_taper_threshold=0.05,
                          dd_taper_factor=0.5)
        self.series = {"BTCUSDT": _candles(_rise_fall_rise())}

    def test_default_off(self):
        self.assertEqual(self.base["dd_taper_threshold"], 0.0)
        v = run_portfolio(self.series, ["BTCUSDT"], CFG, strat=self.strat,
                          params=self.base)
        self.assertEqual(v["taper_shrinks"], 0)
        self.assertGreaterEqual(v["trades"], 1)

    def test_taper_shrinks_reentry_in_drawdown(self):
        base = run_portfolio(self.series, ["BTCUSDT"], CFG,
                             strat=self.strat, params=self.base)
        taper = run_portfolio(self.series, ["BTCUSDT"], CFG,
                              strat=self.strat, params=self.taper)
        self.assertGreaterEqual(taper["taper_shrinks"], 1)
        # Taper shrinks size, it does not block entries.
        self.assertEqual(taper["trades"], base["trades"])
        self.assertNotEqual(taper["final_balance"], base["final_balance"])

    def test_equity_curve_only_when_requested(self):
        v = run_portfolio(self.series, ["BTCUSDT"], CFG, strat=self.strat,
                          params=self.base, include_equity_curve=True)
        self.assertEqual(len(v["equity_curve"]), v["days"])
        v2 = run_portfolio(self.series, ["BTCUSDT"], CFG, strat=self.strat,
                           params=self.base)
        self.assertNotIn("equity_curve", v2)


class TestDrawdownTaperRunner(unittest.TestCase):
    def _entry_notional(self, peak_balance, taper):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = {
            "_project_root": tmp.name,
            "symbols": ["BTCUSDT"], "intervals": ["1h"],
            "risk": {"max_position_fraction": 0.25,
                     "max_slippage_pct": 0.019,
                     "max_volatility_pct": 0.12,
                     "min_avg_quote_volume": 1.0,
                     "risk_fraction_per_trade": 0.02,
                     "volatility_lookback": 24},
            "backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                         "max_hold_bars": {"1d": 365}},
            "runner": {"gate_version": "v2",
                       "initial_balance_usdt": 10000.0,
                       "daily_loss_limit_pct": 0.03,
                       "max_drawdown_pct": 0.30,
                       "killswitch_file": "KILLSWITCH",
                       "max_consecutive_collect_failures": 3,
                       "stale_multiplier": 100000,
                       "strategy_params": (
                           {"E_multi_horizon_trend":
                            {"dd_taper_threshold": 0.05,
                             "dd_taper_factor": 0.5}} if taper else {})},
        }
        conn = dbmod.connect(Path(tmp.name) / "test.db")
        self.addCleanup(conn.close)
        now = 1_700_000_000_000
        closes = [100.0 * (1.003 ** i) for i in range(80)]
        dbmod.upsert_candles(
            conn, _candles(closes, start_ms=now - 80 * DAY))
        rc = runner._runner_cfg(cfg)
        strat = MultiHorizonTrend()
        acct = runner.ensure_account(conn, strat.name, "live-test",
                                     10000.0, now)
        acct["peak_balance"] = peak_balance
        summary = {"entries": 0, "candidates": 0, "rejected": 0,
                   "skipped": 0}
        runner._check_entries(conn, cfg, rc, strat, acct, now, summary)
        rows = conn.execute(
            "SELECT notional FROM paper_positions WHERE strategy=?",
            (strat.name,)).fetchall()
        self.assertEqual(len(rows), 1)
        return rows[0][0]

    def test_runner_taper_halves_entry_in_drawdown(self):
        # Peak 20,000 vs equity 10,000 = 50% DD: taper halves size.
        full = self._entry_notional(10000.0, taper=False)
        tapered = self._entry_notional(20000.0, taper=True)
        self.assertAlmostEqual(tapered, full * 0.5, places=2)

    def test_runner_taper_inactive_at_peak(self):
        full = self._entry_notional(10000.0, taper=False)
        at_peak = self._entry_notional(10000.0, taper=True)
        self.assertAlmostEqual(at_peak, full, places=2)


class TestDeflatedSharpe(unittest.TestCase):
    def test_psr_at_benchmark_is_half(self):
        self.assertAlmostEqual(
            probabilistic_sharpe(0.05, 0.05, 500, 0.0, 3.0), 0.5)

    def test_expected_max_grows_with_trials_shrinks_with_obs(self):
        self.assertGreater(expected_max_sharpe_null(100, 1000),
                           expected_max_sharpe_null(10, 1000))
        self.assertGreater(expected_max_sharpe_null(10, 100),
                           expected_max_sharpe_null(10, 1000))
        self.assertEqual(expected_max_sharpe_null(1, 1000), 0.0)

    def test_dsr_falls_as_trial_count_rises(self):
        rets = [0.01, -0.009, 0.008, -0.007, -0.002, 0.004] * 100
        few = deflated_sharpe(rets, 5)
        many = deflated_sharpe(rets, 500)
        self.assertGreater(few["dsr"], many["dsr"])
        self.assertGreater(few["psr_vs_zero"], few["dsr"])
        self.assertEqual(few["n_obs"], 600)

    def test_ledger_covers_cycles_1_to_9(self):
        self.assertEqual(len(TRIAL_LEDGER), 13)
        self.assertEqual({t["cycle"] for t in TRIAL_LEDGER},
                         set(range(1, 10)))


if __name__ == "__main__":
    unittest.main()
