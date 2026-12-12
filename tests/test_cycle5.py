import unittest
import urllib.error

from cvl import collector
from cvl.cycle5 import run_portfolio
from cvl.models import Candle

DAY = 86400000
BASE = 1_600_000_000_000


def rising_candles(symbol, n=90, start=100.0, daily=0.01):
    """Steady uptrend: D's 28d trailing return stays > +1%."""
    out = []
    price = start
    for i in range(n):
        nxt = price * (1.0 + daily)
        out.append(Candle(symbol, "1d", BASE + i * DAY, price,
                          nxt * 1.001, price * 0.999, nxt, 1000.0,
                          BASE + (i + 1) * DAY - 1, 50_000_000.0, 100))
        price = nxt
    return out


CFG = {
    "risk": {"max_position_fraction": 0.25, "max_slippage_pct": 0.019,
             "max_volatility_pct": 0.12, "min_avg_quote_volume": 1.0,
             "risk_fraction_per_trade": 0.02, "volatility_lookback": 24},
    "backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                 "max_hold_bars": {"1d": 365}},
}
SYMBOLS = ["AAAUSDT", "BBBUSDT", "CCCUSDT",
           "DDDUSDT", "EEEUSDT", "FFFUSDT"]


class TestGrossCap(unittest.TestCase):
    def setUp(self):
        self.series = {s: rising_candles(s) for s in SYMBOLS}

    def test_base_gross_exceeds_cap_when_all_trigger(self):
        base = run_portfolio(self.series, SYMBOLS, CFG, gross_cap=None)
        self.assertGreaterEqual(base["trades"], 6)
        self.assertGreater(base["max_gross_pct"], 0.60)

    def test_cap_limits_gross_exposure(self):
        base = run_portfolio(self.series, SYMBOLS, CFG, gross_cap=None)
        capped = run_portfolio(self.series, SYMBOLS, CFG, gross_cap=0.60)
        # The cap binds at ENTRY only (no rebalancing), so in a steady
        # uptrend MTM gross drifts above 60% afterwards -- but it must
        # stay materially below the uncapped gross.
        self.assertLess(capped["max_gross_pct"], base["max_gross_pct"])
        self.assertGreater(capped["cap_shrinks"] + capped["cap_skips"], 0)

    def test_cap_keeps_trading(self):
        capped = run_portfolio(self.series, SYMBOLS, CFG, gross_cap=0.60)
        self.assertGreaterEqual(capped["trades"], 4)


class TestParseKlines(unittest.TestCase):
    def test_error_object_surfaces_code_and_msg(self):
        # Regression: Binance error JSON iterated as rows used to die
        # with "invalid literal for int() with base 10: 'c'".
        with self.assertRaises(urllib.error.URLError) as ctx:
            collector.parse_klines(
                {"code": -1003, "msg": "Too many requests"},
                "BTCUSDT", "1h")
        self.assertIn("-1003", str(ctx.exception))
        self.assertIn("Too many requests", str(ctx.exception))

    def test_valid_rows_parse(self):
        rows = [[BASE, "100.0", "101.0", "99.0", "100.5", "10.0",
                 BASE + DAY - 1, "1005.0", 42]]
        candles = collector.parse_klines(rows, "BTCUSDT", "1d")
        self.assertEqual(len(candles), 1)
        self.assertEqual(candles[0].close, 100.5)
        self.assertEqual(candles[0].trades, 42)

    def test_malformed_row_rejected(self):
        with self.assertRaises(urllib.error.URLError):
            collector.parse_klines([["x"]], "BTCUSDT", "1d")


if __name__ == "__main__":
    unittest.main()
