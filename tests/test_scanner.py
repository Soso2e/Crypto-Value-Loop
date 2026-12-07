import unittest

from cvl.models import Candle
from cvl.scanner import evaluate_symbol

SCAN_CFG = {"min_candles": 30, "breakout_lookback": 24, "volume_lookback": 24,
            "volume_surge_ratio": 1.5, "momentum_lookback": 6,
            "momentum_threshold_pct": 0.02}


def make_candles(n=40, last_close=100.0, last_volume=100.0, base=100.0):
    out = []
    for i in range(n - 1):
        out.append(Candle("TESTUSDT", "1h", i * 3600000, base, base + 1, base - 1,
                          base, 100.0, i * 3600000 + 3599999, 10000.0, 10))
    out.append(Candle("TESTUSDT", "1h", (n - 1) * 3600000, base, last_close + 1,
                      base - 1, last_close, last_volume,
                      (n - 1) * 3600000 + 3599999, 10000.0, 10))
    return out


class TestScanner(unittest.TestCase):
    def test_breakout_detected_with_context(self):
        cand = evaluate_symbol(make_candles(last_close=105.0), SCAN_CFG)
        self.assertIsNotNone(cand)
        self.assertIn("breakout_prev_high", cand.signals)
        # signal_context is mandatory and carries the evidence numbers
        self.assertIn("breakout", cand.signal_context)
        self.assertEqual(cand.signal_context["breakout"]["prev_high"], 101.0)

    def test_volume_surge_detected(self):
        cand = evaluate_symbol(make_candles(last_close=100.5, last_volume=300.0), SCAN_CFG)
        self.assertIsNotNone(cand)
        self.assertIn("volume_surge", cand.signals)
        self.assertAlmostEqual(cand.signal_context["volume"]["ratio"], 3.0)

    def test_no_signal_returns_none(self):
        self.assertIsNone(evaluate_symbol(make_candles(last_close=99.0), SCAN_CFG))

    def test_insufficient_data_returns_none(self):
        self.assertIsNone(evaluate_symbol(make_candles(n=10, last_close=200.0), SCAN_CFG))


if __name__ == "__main__":
    unittest.main()
