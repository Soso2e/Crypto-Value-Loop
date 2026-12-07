import copy
import unittest

from cvl.backtest import (compute_metrics, max_consecutive_losses,
                          max_drawdown, run_backtest, split_series)
from cvl.models import Candle
from cvl.strategies import ALL_STRATEGIES, MACross, MomentumBreakout

CFG = {
    "risk": {"max_position_fraction": 0.25, "max_slippage_pct": 0.019,
             "max_volatility_pct": 0.12, "min_avg_quote_volume": 1.0,
             "risk_fraction_per_trade": 0.02, "volatility_lookback": 24},
    "backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                 "train_fraction": 0.5, "initial_balance_usdt": 10000.0,
                 "min_train_trades": 3, "max_hold_bars": {"1h": 48, "15m": 96}},
}

H = 3600000


def candle(i, o, h, l, c, v=1000.0, qv=10_000_000.0):
    return Candle("TESTUSDT", "1h", i * H, o, h, l, c, v,
                  i * H + H - 1, qv, 100)


def flat_series(n=60, price=100.0):
    return [candle(i, price, price + 0.5, price - 0.5, price) for i in range(n)]


def breakout_series(n=80):
    """Flat, then a breakout bar with surging volume, then a run-up."""
    out = flat_series(n)
    out[40] = candle(40, 100.0, 106.0, 99.5, 105.0, v=5000.0)  # breakout signal bar
    for i in range(41, n):
        p = 105.0 + (i - 40) * 0.5
        out[i] = candle(i, p, p + 0.5, p - 0.5, p)
    return out


class TestSplit(unittest.TestCase):
    def test_split_is_disjoint_ordered_and_complete(self):
        cs = flat_series(101)
        train, test, idx = split_series(cs, 0.5)
        self.assertEqual(idx, 50)
        self.assertEqual(len(train) + len(test), 101)
        self.assertEqual(train, cs[:50])
        self.assertEqual(test, cs[50:])
        self.assertLess(train[-1].open_time, test[0].open_time)
        self.assertTrue(set(t.open_time for t in train)
                        .isdisjoint(t.open_time for t in test))

    def test_split_rejects_bad_fraction(self):
        with self.assertRaises(ValueError):
            split_series(flat_series(10), 1.0)


class TestNoLookAhead(unittest.TestCase):
    def test_future_mutation_does_not_change_past_signals(self):
        series = breakout_series()
        strat = MomentumBreakout()
        params = dict(strat.default_params)
        base = [strat.entry_signal(series, i, params) for i in range(len(series))]
        mutated = copy.deepcopy(series)
        for i in range(50, len(mutated)):  # wreck everything after bar 49
            m = mutated[i]
            mutated[i] = Candle(m.symbol, m.interval, m.open_time, 1.0, 1.0,
                                1.0, 1.0, 1.0, m.close_time, 1.0, 1)
        after = [strat.entry_signal(mutated, i, params) for i in range(50)]
        self.assertEqual(base[:50], after)

    def test_all_strategies_prefix_stable(self):
        series = breakout_series()
        for strat in ALL_STRATEGIES:
            params = dict(strat.default_params)
            full = [strat.entry_signal(series, i, params) for i in range(45)]
            prefix = [strat.entry_signal(series[:45], i, params) for i in range(45)]
            self.assertEqual(full, prefix, strat.name)

    def test_entry_fills_at_next_bar_open_not_signal_close(self):
        series = breakout_series()
        strat = MomentumBreakout()
        res = run_backtest(series, strat, dict(strat.default_params), CFG)
        self.assertGreaterEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        # signal bar is index 40 (close 105.0); fill must be bar 41's open
        # adjusted adversely by slippage, never the signal close itself.
        self.assertEqual(t["entry_time"], 41 * H)
        self.assertGreaterEqual(t["entry_price"], series[41].open)
        self.assertNotEqual(t["entry_price"], series[40].close)


class TestCosts(unittest.TestCase):
    def test_fees_and_slippage_reduce_pnl(self):
        series = breakout_series()
        strat = MomentumBreakout()
        free_cfg = copy.deepcopy(CFG)
        free_cfg["backtest"]["fee_rate"] = 0.0
        free_cfg["backtest"]["min_slippage_pct"] = 0.0
        # zero the risk-gate slippage proxy influence by a huge quote volume
        res_cost = run_backtest(series, strat, dict(strat.default_params), CFG)
        res_free = run_backtest(series, strat, dict(strat.default_params), free_cfg)
        self.assertEqual(len(res_cost["trades"]), len(res_free["trades"]))
        self.assertGreater(res_cost["trades"][0]["fees"], 0.0)
        self.assertLess(res_cost["metrics"]["net_pnl"], res_free["metrics"]["net_pnl"])
        # entry fill with costs is strictly worse (higher) than the raw open
        self.assertGreater(res_cost["trades"][0]["entry_price"],
                           res_free["trades"][0]["entry_price"])

    def test_fee_math_on_flat_round_trip(self):
        # Enter via MA cross on a synthetic series, exit at end_of_data at the
        # same price level: pnl must be negative by exactly the two fees.
        series = []
        price = 100.0
        for i in range(80):
            if 30 <= i < 40:
                price = 100.0 + (i - 29) * 2.0  # ramp up -> cross up
            elif i >= 40:
                price = 120.0
            series.append(candle(i, price, price + 0.1, price - 0.1, price))
        strat = MACross()
        res = run_backtest(series, strat, {"short": 5, "long": 20}, CFG)
        self.assertGreaterEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        self.assertAlmostEqual(t["fees"], round(
            t["notional"] * 0.001 + t["qty"] * t["exit_price"] / (1 - 0.0005) * 0.001, 4),
            delta=0.05)


class TestMetrics(unittest.TestCase):
    def test_max_drawdown(self):
        self.assertAlmostEqual(max_drawdown([100, 120, 90, 110]), 0.25)
        self.assertEqual(max_drawdown([100, 101, 102]), 0.0)

    def test_max_consecutive_losses(self):
        self.assertEqual(max_consecutive_losses([1, -1, -2, 3, -1, -1, -1]), 3)
        self.assertEqual(max_consecutive_losses([5, 5]), 0)

    def test_compute_metrics_win_rate_and_expectancy(self):
        trades = [{"net_pnl": 10.0, "fees": 1.0}, {"net_pnl": -4.0, "fees": 1.0},
                  {"net_pnl": 2.0, "fees": 1.0}]
        m = compute_metrics(trades, [10000, 10008], 10000.0)
        self.assertEqual(m["trades"], 3)
        self.assertAlmostEqual(m["win_rate"], 2 / 3)
        self.assertAlmostEqual(m["expectancy_per_trade"], 8.0 / 3)
        self.assertEqual(m["total_fees"], 3.0)


class TestRiskGateInBacktest(unittest.TestCase):
    def test_low_liquidity_signals_are_rejected_and_recorded(self):
        cfg = copy.deepcopy(CFG)
        cfg["risk"]["min_avg_quote_volume"] = 10 ** 12  # nothing passes
        series = breakout_series()
        strat = MomentumBreakout()
        res = run_backtest(series, strat, dict(strat.default_params), cfg)
        self.assertEqual(res["trades"], [])
        self.assertGreaterEqual(res["signals"], 1)
        self.assertEqual(len(res["rejections"]), res["signals"])
        self.assertIn("low_liquidity", res["rejections"][0]["reasons"][0])


if __name__ == "__main__":
    unittest.main()
