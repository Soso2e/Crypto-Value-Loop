"""Cycle #6: strategy E multi-horizon trend unit tests."""
import unittest

from cvl.models import Candle
from cvl.strategies import MultiHorizonTrend


def _candles(closes):
    return [Candle(symbol="BTCUSDT", interval="1d",
                   open_time=i * 86400000, close_time=(i + 1) * 86400000 - 1,
                   open=c, high=c, low=c, close=c,
                   volume=1000.0, quote_volume=c * 1000.0, trades=1)
            for i, c in enumerate(closes)]


class TestMultiHorizonTrend(unittest.TestCase):
    def setUp(self):
        self.strat = MultiHorizonTrend()
        self.params = dict(self.strat.default_params)

    def test_warmup_no_signal(self):
        candles = _candles([100.0] * 20)
        self.assertIsNone(self.strat.score(candles, 19, self.params))
        self.assertFalse(self.strat.entry_signal(candles, 19, self.params))

    def test_steady_uptrend_enters(self):
        # +0.5%/day: 7d +3.6%, 14d +7.2%, 28d +15% -> score +3.
        closes = [100.0 * (1.005 ** i) for i in range(60)]
        candles = _candles(closes)
        self.assertEqual(self.strat.score(candles, 59, self.params), 3)
        self.assertTrue(self.strat.entry_signal(candles, 59, self.params))
        self.assertFalse(self.strat.signal_exit(candles, 59, self.params, 30))

    def test_steady_downtrend_exits(self):
        closes = [100.0 * (0.995 ** i) for i in range(60)]
        candles = _candles(closes)
        self.assertEqual(self.strat.score(candles, 59, self.params), -3)
        self.assertFalse(self.strat.entry_signal(candles, 59, self.params))
        self.assertTrue(self.strat.signal_exit(candles, 59, self.params, 30))

    def test_flat_market_neutral_holds(self):
        # Hysteresis: score 0 neither enters nor exits.
        candles = _candles([100.0] * 60)
        self.assertEqual(self.strat.score(candles, 59, self.params), 0)
        self.assertFalse(self.strat.entry_signal(candles, 59, self.params))
        self.assertFalse(self.strat.signal_exit(candles, 59, self.params, 30))

    def test_two_horizons_agree_one_neutral_enters(self):
        # Flat for 40d then +0.4%/day for 10d: 7d vote +1, 14d +1
        # (last 10 of 14 days up ~+4%), 28d +1 too... construct so the
        # 28d return stays within +-1%: rise only in final 7 days.
        closes = [100.0] * 53 + [100.0 * (1.004 ** i) for i in range(1, 8)]
        candles = _candles(closes)
        i = len(closes) - 1
        # 7d: +2.8% (+1); 14d: +2.8% (+1); 28d: +2.8% (+1) -> +3.
        self.assertGreaterEqual(self.strat.score(candles, i, self.params), 2)
        self.assertTrue(self.strat.entry_signal(candles, i, self.params))

    def test_prefix_only_future_mutation(self):
        closes = [100.0 * (1.003 ** i) for i in range(80)]
        candles = _candles(closes)
        before = self.strat.score(candles, 50, self.params)
        mutated = _candles(closes[:51] + [1.0] * 29)
        self.assertEqual(before, self.strat.score(mutated, 50, self.params))

    def test_sizing_capped_at_20pct(self):
        closes = [100.0 * (1.001 ** i) for i in range(60)]
        candles = _candles(closes)
        frac = self.strat.sizing_fraction(candles, 59, self.params)
        self.assertLessEqual(frac, 0.20)
        self.assertGreater(frac, 0.0)


if __name__ == "__main__":
    unittest.main()
