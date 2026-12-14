"""Cycle #10: funding carry model math tests (synthetic data only)."""
import unittest

from cvl.cycle10 import CAPITAL, run_carry

H8 = 8 * 3600 * 1000


def _series(rates, start=0):
    return [(start + i * H8, r) for i, r in enumerate(rates)]


class TestCarry(unittest.TestCase):
    def test_always_on_collects_funding_minus_fees(self):
        # 1 symbol present in dict but notional splits across 6;
        # use all 6 symbols with identical series for clean math.
        funding = {s: _series([0.0001] * 30) for s in
                   ["BTCUSDT", "ETHUSDT", "SOLUSDT",
                    "BNBUSDT", "XRPUSDT", "DOGEUSDT"]}
        r = run_carry(funding, conditional=False)
        notional_each = CAPITAL / 1.5 / 6
        expected_funding = 0.0001 * notional_each * 30 * 6
        expected_fees = 0.003 * notional_each * 6  # one round trip each
        self.assertAlmostEqual(r["funding_collected"], expected_funding, places=2)
        self.assertAlmostEqual(r["fees_paid"], expected_fees, places=2)
        self.assertAlmostEqual(r["net_pnl"],
                               expected_funding - expected_fees, places=2)
        self.assertEqual(r["negative_settlements"], 0)

    def test_negative_funding_loses(self):
        funding = {s: _series([-0.0002] * 10) for s in
                   ["BTCUSDT", "ETHUSDT", "SOLUSDT",
                    "BNBUSDT", "XRPUSDT", "DOGEUSDT"]}
        r = run_carry(funding, conditional=False)
        self.assertLess(r["net_pnl"], 0)
        self.assertEqual(r["negative_settlements"], 60)

    def test_conditional_stays_out_when_trailing_negative(self):
        funding = {s: _series([-0.0001] * 40) for s in
                   ["BTCUSDT", "ETHUSDT", "SOLUSDT",
                    "BNBUSDT", "XRPUSDT", "DOGEUSDT"]}
        r = run_carry(funding, conditional=True)
        self.assertEqual(r["held_settlements"], 0)
        self.assertEqual(r["net_pnl"], 0.0)

    def test_conditional_enters_after_positive_trailing(self):
        funding = {s: _series([0.0001] * 40) for s in
                   ["BTCUSDT", "ETHUSDT", "SOLUSDT",
                    "BNBUSDT", "XRPUSDT", "DOGEUSDT"]}
        r = run_carry(funding, conditional=True)
        # first 21 settlements are warmup (trailing unknown), then held
        self.assertEqual(r["held_settlements"], (40 - 21) * 6)
        self.assertGreater(r["funding_collected"], 0)


if __name__ == "__main__":
    unittest.main()
