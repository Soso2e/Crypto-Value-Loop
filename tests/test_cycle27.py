"""Cycle #27: A breakout-extension cap + B uptick confirmation."""
import unittest

from cvl.cycle27 import A_EXTENSION_PCT
from cvl.models import Candle
from cvl.strategies import MeanReversion, MomentumBreakout

H = 3600000


def candle(i, c, v=1000.0):
    return Candle("TESTUSDT", "1h", i * H, c, c + 0.5, c - 0.5, c, v,
                  i * H + H - 1, 10_000_000.0, 100)


class TestBreakoutExtensionCap(unittest.TestCase):
    def _series(self, last_close):
        # 30 flat bars at 100 (prev high 100.5), then a breakout bar
        # with surge volume and sustained previous-bar volume.
        out = [candle(i, 100.0) for i in range(30)]
        out.append(candle(30, last_close, v=5000.0))
        return out

    def test_default_off_keeps_live_behaviour(self):
        a = MomentumBreakout()
        params = dict(a.default_params, volume_persistence=1)
        self.assertTrue(a.entry_signal(self._series(105.0), 30, params))

    def test_extended_breakout_blocked_small_breakout_allowed(self):
        a = MomentumBreakout()
        params = dict(a.default_params, volume_persistence=1,
                      max_breakout_extension_pct=A_EXTENSION_PCT)
        # prev high 100.5; cap = 101.505. 105 is extended, 101 is not.
        self.assertFalse(a.entry_signal(self._series(105.0), 30, params))
        self.assertTrue(a.entry_signal(self._series(101.0), 30, params))

    def test_extension_constant_is_1pct(self):
        self.assertEqual(A_EXTENSION_PCT, 0.01)


class TestUptickConfirmation(unittest.TestCase):
    def test_default_off_keeps_live_behaviour(self):
        b = MeanReversion()
        series = [candle(i, 100.0) for i in range(30)]
        series.append(candle(30, 90.0))
        self.assertTrue(b.entry_signal(series, 30, dict(b.default_params)))

    def test_falling_dip_blocked_uptick_allowed(self):
        b = MeanReversion()
        params = dict(b.default_params, require_uptick=1)
        falling = [candle(i, 100.0) for i in range(30)]
        falling.append(candle(30, 90.0))
        self.assertFalse(b.entry_signal(falling, 30, params))
        # Dip to 89 then a first uptick bar closing at 90 (still deep
        # oversold: z << -2, RSI low) passes.
        uptick = [candle(i, 100.0) for i in range(29)]
        uptick.append(candle(29, 89.0))
        uptick.append(candle(30, 90.0))
        self.assertTrue(b.entry_signal(uptick, 30, params))


if __name__ == "__main__":
    unittest.main()
