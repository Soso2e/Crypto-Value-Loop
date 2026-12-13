import unittest

from cvl.cycle7 import DailyRegime, MeanReversionNoDownRegime
from cvl.models import Candle

DAY = 86400 * 1000


def daily(symbol, closes):
    return [Candle(symbol=symbol, interval="1d", open_time=i * DAY,
                   close_time=(i + 1) * DAY - 1, open=c, high=c, low=c,
                   close=c, volume=1.0, quote_volume=c, trades=1)
            for i, c in enumerate(closes)]


class TestDailyRegime(unittest.TestCase):
    def test_classification_and_no_lookahead(self):
        # 29 flat days at 100, then a jump to 110 on day 29.
        closes = [100.0] * 29 + [110.0]
        regime = DailyRegime({"BTCUSDT": daily("BTCUSDT", closes)})
        # Before the jump day closes: 28d return 0% -> flat.
        self.assertEqual(regime.regime_at("BTCUSDT", 29 * DAY - 1), "flat")
        # After it closes: +10% vs 28 days earlier -> up.
        self.assertEqual(regime.regime_at("BTCUSDT", 30 * DAY - 1), "up")

    def test_down_and_unknown(self):
        closes = [100.0] * 29 + [90.0]
        regime = DailyRegime({"BTCUSDT": daily("BTCUSDT", closes)})
        self.assertEqual(regime.regime_at("BTCUSDT", 30 * DAY - 1), "down")
        self.assertEqual(regime.regime_at("BTCUSDT", 10 * DAY), "unknown")
        self.assertEqual(regime.regime_at("ETHUSDT", 30 * DAY), "unknown")

    def test_filter_blocks_only_down(self):
        closes = [100.0] * 29 + [90.0]
        regime = DailyRegime({"BTCUSDT": daily("BTCUSDT", closes)})
        strategy = MeanReversionNoDownRegime(regime)
        # Oversold series that triggers plain B at the last bar.
        prices = [100.0] * 30 + [100.0 - i for i in range(1, 16)]
        bars = [Candle(symbol="BTCUSDT", interval="15m",
                       open_time=30 * DAY + i * 900000,
                       close_time=30 * DAY + (i + 1) * 900000 - 1,
                       open=p, high=p, low=p, close=p, volume=1.0,
                       quote_volume=p, trades=1)
                for i, p in enumerate(prices)]
        params = dict(strategy.default_params)
        self.assertFalse(strategy.entry_signal(bars, len(bars) - 1, params))


if __name__ == "__main__":
    unittest.main()
