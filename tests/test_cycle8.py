"""Cycle #8: E long-term regime filter + portfolio warmup tests."""
import unittest

from cvl.cycle5 import run_portfolio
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


def _candles(closes, symbol="BTCUSDT"):
    return [Candle(symbol=symbol, interval="1d",
                   open_time=i * DAY, close_time=(i + 1) * DAY - 1,
                   open=c, high=c, low=c, close=c,
                   volume=100000.0, quote_volume=c * 100000.0, trades=1)
            for i, c in enumerate(closes)]


class TestLongTrendFilter(unittest.TestCase):
    def setUp(self):
        self.strat = MultiHorizonTrend()
        self.base = dict(self.strat.default_params)
        self.filt = dict(self.base, long_trend_window=200)

    def test_default_off_unchanged(self):
        # Bear-market rally: long decline, then a strong final month.
        closes = [200.0 * (0.995 ** i) for i in range(220)]
        closes += [closes[-1] * (1.01 ** i) for i in range(1, 31)]
        candles = _candles(closes)
        i = len(closes) - 1
        self.assertGreaterEqual(self.strat.score(candles, i, self.base), 2)
        self.assertTrue(self.strat.entry_signal(candles, i, self.base))

    def test_filter_blocks_below_sma200(self):
        closes = [200.0 * (0.995 ** i) for i in range(220)]
        closes += [closes[-1] * (1.01 ** i) for i in range(1, 31)]
        candles = _candles(closes)
        i = len(closes) - 1
        sma200 = sum(closes[i - 199:i + 1]) / 200
        self.assertLess(closes[i], sma200)  # still below long trend
        self.assertFalse(self.strat.entry_signal(candles, i, self.filt))

    def test_filter_allows_above_sma200(self):
        closes = [100.0 * (1.003 ** i) for i in range(260)]
        candles = _candles(closes)
        i = len(closes) - 1
        self.assertTrue(self.strat.entry_signal(candles, i, self.filt))

    def test_filter_needs_full_window(self):
        closes = [100.0 * (1.005 ** i) for i in range(100)]
        candles = _candles(closes)
        self.assertFalse(
            self.strat.entry_signal(candles, 99, self.filt))


class TestPortfolioWarmup(unittest.TestCase):
    def test_warmup_bars_do_not_trade(self):
        # Uptrend throughout: without warmup E enters early; with a
        # warmup covering the whole series nothing can trade and the
        # equity curve is empty.
        closes = [100.0 * (1.003 ** i) for i in range(120)]
        series = {"BTCUSDT": _candles(closes)}
        strat = MultiHorizonTrend()
        warm = run_portfolio(series, ["BTCUSDT"], CFG, strat=strat,
                             warmup_days=120)
        self.assertEqual(warm["trades"], 0)
        self.assertEqual(warm["days"], 0)
        self.assertEqual(warm["final_balance"], 10000.0)
        # Trading only in the last 20 days: period/days reflect that.
        part = run_portfolio(series, ["BTCUSDT"], CFG, strat=strat,
                             warmup_days=100)
        self.assertEqual(part["days"], 20)
        self.assertEqual(part["warmup_days"], 100)


if __name__ == "__main__":
    unittest.main()
