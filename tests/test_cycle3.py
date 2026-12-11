import unittest

from cvl.models import Candle
from cvl.strategies import ALL_STRATEGIES, MeanReversion, SlowTrend

H = 3600000


def candle(i, c, v=1000.0):
    return Candle("TESTUSDT", "1h", i * H, c, c + 0.5, c - 0.5, c, v,
                  i * H + H - 1, 10_000_000.0, 100)


class TestVolumeShockCondition(unittest.TestCase):
    def _dip_series(self, last_volume):
        # Flat at 100, then a sharp dip bar (z << -2, RSI low).
        out = [candle(i, 100.0) for i in range(30)]
        out.append(candle(30, 90.0, v=last_volume))
        return out

    def test_default_off_keeps_live_behaviour(self):
        b = MeanReversion()
        series = self._dip_series(1000.0)
        self.assertTrue(b.entry_signal(series, 30, dict(b.default_params)))

    def test_shock_requires_surge_volume(self):
        b = MeanReversion()
        params = dict(b.default_params, volume_shock_ratio=1.5)
        self.assertFalse(b.entry_signal(self._dip_series(1000.0), 30, params))
        self.assertTrue(b.entry_signal(self._dip_series(2000.0), 30, params))


class TestSlowTrendPrototype(unittest.TestCase):
    def test_not_in_live_strategy_set(self):
        self.assertNotIn(SlowTrend.name, [s.name for s in ALL_STRATEGIES])

    def test_cross_up_entry_and_cross_down_exit(self):
        d = SlowTrend()
        params = {"window": 5}
        # Decline then rise through SMA(5); then fall back through it.
        closes = [100, 99, 98, 97, 96, 95, 96, 98, 101, 104, 100, 95, 90]
        series = [candle(i, float(c)) for i, c in enumerate(closes)]
        entries = [i for i in range(len(series))
                   if d.entry_signal(series, i, params)]
        exits = [i for i in range(len(series))
                 if d.signal_exit(series, i, params, 0)]
        self.assertTrue(entries)
        self.assertTrue(exits)
        self.assertLess(entries[0], exits[-1])

    def test_prefix_stable(self):
        d = SlowTrend()
        params = {"window": 5}
        series = [candle(i, 100.0 + (i % 7)) for i in range(40)]
        full = [d.entry_signal(series, i, params) for i in range(30)]
        prefix = [d.entry_signal(series[:30], i, params) for i in range(30)]
        self.assertEqual(full, prefix)


if __name__ == "__main__":
    unittest.main()
