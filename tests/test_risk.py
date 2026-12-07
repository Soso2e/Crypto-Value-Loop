import unittest

from cvl.models import Candle, SignalCandidate
from cvl.risk import calculate_position_size, evaluate

RISK_CFG = {"risk_fraction_per_trade": 0.02, "max_position_fraction": 0.25,
            "min_avg_quote_volume": 1_000_000, "max_volatility_pct": 0.12,
            "max_slippage_pct": 0.019, "volatility_lookback": 24}


def candles(quote_volume=5_000_000.0, range_pct=0.02, n=30, price=100.0):
    return [Candle("TESTUSDT", "1h", i * 3600000, price,
                   price * (1 + range_pct / 2), price * (1 - range_pct / 2),
                   price, 1000.0, i * 3600000 + 1, quote_volume, 10)
            for i in range(n)]


def candidate():
    return SignalCandidate("TESTUSDT", "1h", 0, 100.0, ["breakout_prev_high"],
                           {"close": 100.0}, 1.0)


class TestSizing(unittest.TestCase):
    def test_size_scales_with_balance_not_fixed(self):
        n1, _ = calculate_position_size(10_000, 100.0, 0.02, RISK_CFG)
        n2, _ = calculate_position_size(20_000, 100.0, 0.02, RISK_CFG)
        self.assertGreater(n1, 0)
        self.assertAlmostEqual(n2, n1 * 2, places=1)

    def test_size_capped_by_max_fraction(self):
        notional, _ = calculate_position_size(10_000, 100.0, 0.0, RISK_CFG)
        self.assertLessEqual(notional, 10_000 * 0.25)

    def test_higher_volatility_reduces_size(self):
        n_low, _ = calculate_position_size(10_000, 100.0, 0.01, RISK_CFG)
        n_high, _ = calculate_position_size(10_000, 100.0, 0.10, RISK_CFG)
        self.assertLess(n_high, n_low)

    def test_zero_balance_gives_zero(self):
        self.assertEqual(calculate_position_size(0, 100.0, 0.02, RISK_CFG), (0.0, 0.0))


class TestRiskGate(unittest.TestCase):
    def test_low_liquidity_rejected(self):
        d = evaluate(candidate(), candles(quote_volume=100.0), 10_000, RISK_CFG)
        self.assertFalse(d.approved)
        self.assertTrue(any("low_liquidity" in r for r in d.reasons))

    def test_excess_volatility_rejected(self):
        d = evaluate(candidate(), candles(range_pct=0.30), 10_000, RISK_CFG)
        self.assertFalse(d.approved)
        self.assertTrue(any("excess_volatility" in r for r in d.reasons))

    def test_healthy_candidate_approved(self):
        d = evaluate(candidate(), candles(), 10_000, RISK_CFG)
        self.assertTrue(d.approved, d.reasons)
        self.assertGreater(d.position_notional_usdt, 0)


if __name__ == "__main__":
    unittest.main()
