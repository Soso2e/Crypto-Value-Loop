"""Cycle #22: cadence stride mechanics + verdict logic."""
import unittest

from cvl.backtest import run_backtest
from cvl.cycle22 import evaluate_cadence, evaluate_jackknife, phase_average
from cvl.models import Candle


class AlwaysSignal:
    name = "always"
    default_params = {}
    exit_cfg = {"stop_loss_pct": 0.5, "take_profit_pct": 0.5}

    def entry_signal(self, candles, i, params):
        return True

    def signal_exit(self, candles, i, params, entry_index):
        return i > entry_index


def candles(n=40):
    out = []
    for i in range(n):
        t = i * 900_000
        out.append(Candle(symbol="BTCUSDT", interval="15m",
                          open_time=t, close_time=t + 899_999,
                          open=100.0, high=100.0, low=100.0,
                          close=100.0, volume=1000.0,
                          quote_volume=10_000_000.0, trades=100))
    return out


CFG = {"backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                    "initial_balance_usdt": 10000.0,
                    "max_hold_bars": {"15m": 96}},
       "risk": {"max_position_fraction": 0.25, "max_slippage_pct": 0.019,
                "max_volatility_pct": 0.12,
                "min_avg_quote_volume": 1_000_000.0,
                "risk_fraction_per_trade": 0.02,
                "volatility_lookback": 24}}


class TestDecisionStride(unittest.TestCase):
    def test_stride1_is_default_behaviour(self):
        a = run_backtest(candles(), AlwaysSignal(), {}, CFG,
                         gate_version="v2")
        b = run_backtest(candles(), AlwaysSignal(), {}, CFG,
                         gate_version="v2", decision_stride=1,
                         decision_phase=0)
        self.assertEqual(a["trades"], b["trades"])
        self.assertGreater(len(a["trades"]), 0)

    def test_stride2_evaluates_fewer_entries(self):
        full = run_backtest(candles(), AlwaysSignal(), {}, CFG,
                            gate_version="v2")
        for phase in (0, 1):
            sub = run_backtest(candles(), AlwaysSignal(), {}, CFG,
                               gate_version="v2", decision_stride=2,
                               decision_phase=phase)
            self.assertLess(sub["signals"], full["signals"])

    def test_invalid_phase_rejected(self):
        with self.assertRaises(ValueError):
            run_backtest(candles(), AlwaysSignal(), {}, CFG,
                         decision_stride=2, decision_phase=2)


def _s(exp):
    return {"expectancy": exp}


class TestVerdicts(unittest.TestCase):
    def test_cadence_requires_all_four(self):
        full = {k: {"train": _s(-5.0), "test": _s(-5.0)}
                for k in ("A", "B")}
        stride = {k: {"train": _s(-8.0), "test": _s(-8.0)}
                  for k in ("A", "B")}
        v = evaluate_cadence(full, stride)
        self.assertTrue(v["missed_bars_material_cost"])
        self.assertFalse(v["live_change_today"])
        stride["B"]["test"] = _s(-4.0)
        self.assertFalse(
            evaluate_cadence(full, stride)["missed_bars_material_cost"])

    def test_phase_average_means_not_selects(self):
        avg = phase_average([
            {"trades": 10, "wins": 4, "win_rate": 0.4, "net_pnl": -100.0,
             "expectancy": -10.0, "max_concurrent": 3,
             "worst_24h_realised": -50.0},
            {"trades": 20, "wins": 6, "win_rate": 0.3, "net_pnl": -100.0,
             "expectancy": -5.0, "max_concurrent": 5,
             "worst_24h_realised": -70.0}])
        self.assertEqual(avg["expectancy"], -7.5)
        self.assertEqual(avg["trades"], 15.0)

    def test_jackknife_robustness(self):
        full = {"train": {"net_pnl": 100.0}, "test": {"net_pnl": 200.0}}
        drop = {s: {"train": {"net_pnl": 80.0},
                    "test": {"net_pnl": 150.0}} for s in ("X", "Y")}
        self.assertTrue(evaluate_jackknife(full, drop)["robust"])
        drop["Y"]["test"]["net_pnl"] = 90.0  # < 50% of full test
        v = evaluate_jackknife(full, drop)
        self.assertFalse(v["robust"])
        self.assertFalse(
            v["checks"]["worst_drop_one_test_at_least_half_of_full"])


if __name__ == "__main__":
    unittest.main()
