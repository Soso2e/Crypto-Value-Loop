"""Cycle #28: A close-location filter + B half-mean exit."""
import unittest

from cvl.cycle28 import A_MIN_CLOSE_LOCATION, B_EXIT_Z
from cvl.models import Candle
from cvl.strategies import MeanReversion, MomentumBreakout

H = 3600000


def candle(i, c, v=1000.0, hi=None, lo=None):
    return Candle("TESTUSDT", "1h", i * H, c,
                  c + 0.5 if hi is None else hi,
                  c - 0.5 if lo is None else lo, c, v,
                  i * H + H - 1, 10_000_000.0, 100)


class TestCloseLocation(unittest.TestCase):
    def _series(self, hi, lo, close=102.0):
        out = [candle(i, 100.0) for i in range(30)]
        out.append(candle(30, close, v=5000.0, hi=hi, lo=lo))
        return out

    def test_default_off_keeps_live_behaviour(self):
        a = MomentumBreakout()
        params = dict(a.default_params, volume_persistence=1)
        # Close near the low of a wide bar still enters by default.
        self.assertTrue(a.entry_signal(
            self._series(110.0, 101.0), 30, params))

    def test_faded_breakout_blocked_strong_close_allowed(self):
        a = MomentumBreakout()
        params = dict(a.default_params, volume_persistence=1,
                      min_close_location=A_MIN_CLOSE_LOCATION)
        # (102-101)/(110-101)=0.11 < 0.5: faded intrabar, blocked.
        self.assertFalse(a.entry_signal(
            self._series(110.0, 101.0), 30, params))
        # (102-100)/(103-100)=0.67 >= 0.5: strong close, allowed.
        self.assertTrue(a.entry_signal(
            self._series(103.0, 100.0), 30, params))

    def test_constant_is_half(self):
        self.assertEqual(A_MIN_CLOSE_LOCATION, 0.5)


class TestHalfMeanExit(unittest.TestCase):
    def test_default_off_waits_for_mean(self):
        b = MeanReversion()
        # 29 bars at 100 then a dip bar at 95: close < SMA, no exit
        # under the default full-mean rule.
        series = [candle(i, 100.0) for i in range(29)]
        series.append(candle(29, 95.0))
        self.assertFalse(b.signal_exit(
            series, 29, dict(b.default_params), 25))

    def test_exit_z_fires_before_mean(self):
        b = MeanReversion()
        params = dict(b.default_params, exit_z=B_EXIT_Z)
        # Deep dip then partial bounce: z back above -1 while close
        # is still below the SMA -> half-mean exit fires, default not.
        series = [candle(i, 100.0) for i in range(25)]
        series += [candle(25 + j, c) for j, c in
                   enumerate([90.0, 88.0, 89.0, 92.0, 95.0])]
        i = len(series) - 1
        z = b._zscore(series, i, 20)
        self.assertIsNotNone(z)
        self.assertGreaterEqual(z, B_EXIT_Z)
        self.assertTrue(b.signal_exit(series, i, params, 25))
        self.assertFalse(b.signal_exit(
            series, i, dict(b.default_params), 25))

    def test_exit_z_constant(self):
        self.assertEqual(B_EXIT_Z, -1.0)


if __name__ == "__main__":
    unittest.main()
