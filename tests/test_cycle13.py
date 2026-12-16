"""Cycle #13: funding-crowding block mechanics + collector skip."""
import unittest
from unittest import mock

from cvl import collector, db as dbmod
from cvl.cycle13 import make_entry_blocked, trailing_funding_mean
from cvl.models import Candle

H = 3600 * 1000
DAY = 24 * H


def settlements(n=30, rate=0.0006, start=0):
    return [(start + i * 8 * H, rate) for i in range(n)]


class TestTrailingFundingMean(unittest.TestCase):
    def test_mean_of_last_21(self):
        s = settlements(30, rate=0.001)
        decision = s[-1][0] + H
        self.assertAlmostEqual(trailing_funding_mean(s, decision), 0.001)

    def test_insufficient_history_is_none(self):
        s = settlements(20)
        self.assertIsNone(trailing_funding_mean(s, s[-1][0] + H))

    def test_stale_data_is_none(self):
        s = settlements(30)
        decision = s[-1][0] + 25 * H
        self.assertIsNone(trailing_funding_mean(s, decision))

    def test_future_settlements_not_used(self):
        s = settlements(21, rate=0.0) + [(21 * 8 * H, 1.0)]
        decision = 20 * 8 * H + H
        self.assertAlmostEqual(trailing_funding_mean(s, decision), 0.0)


class TestEntryBlocked(unittest.TestCase):
    def bar(self, close_time):
        return Candle(symbol="BTCUSDT", interval="1d", open_time=0,
                      open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0,
                      close_time=close_time, quote_volume=1.0, trades=1)

    def test_crowded_funding_blocks(self):
        s = settlements(30, rate=0.0006)  # > 0.05%/8h threshold
        blocked = make_entry_blocked({"BTCUSDT": s})
        self.assertTrue(blocked("BTCUSDT", self.bar(s[-1][0] + H)))

    def test_baseline_funding_does_not_block(self):
        s = settlements(30, rate=0.0001)  # 0.01%/8h baseline
        blocked = make_entry_blocked({"BTCUSDT": s})
        self.assertFalse(blocked("BTCUSDT", self.bar(s[-1][0] + H)))

    def test_unknown_symbol_does_not_block(self):
        blocked = make_entry_blocked({})
        self.assertFalse(blocked("BTCUSDT", self.bar(DAY)))


class TestCollectorSkip(unittest.TestCase):
    def setUp(self):
        self.conn = dbmod.connect(":memory:")
        self.cfg = {"symbols": ["BTCUSDT"], "intervals": ["15m", "1d"],
                    "base_url": "https://example.invalid",
                    "klines_limit": 200, "request_sleep_sec": 0}
        self.now = 100 * DAY

    def _store(self, interval, open_time, close_time):
        dbmod.upsert_candles(self.conn, [Candle(
            symbol="BTCUSDT", interval=interval, open_time=open_time,
            open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0,
            close_time=close_time, quote_volume=1.0, trades=1)])

    def test_forming_bar_series_is_skipped(self):
        # 1d forming bar already stored; 15m latest bar closed.
        self._store("1d", self.now - H, self.now + 23 * H)
        self._store("15m", self.now - H, self.now - H + 900_000)
        fetched = []

        def fake_fetch(base, symbol, interval, limit=200, **kw):
            fetched.append(interval)
            return []

        with mock.patch.object(collector, "fetch_klines", fake_fetch):
            res = collector.collect_all(self.conn, self.cfg,
                                        now_ms=self.now)
        self.assertEqual(fetched, ["15m"])
        self.assertEqual(res["skipped_fresh"], 1)
        self.assertEqual(res["errors"], [])

    def test_no_stored_bar_fetches(self):
        fetched = []

        def fake_fetch(base, symbol, interval, limit=200, **kw):
            fetched.append(interval)
            return []

        with mock.patch.object(collector, "fetch_klines", fake_fetch):
            res = collector.collect_all(self.conn, self.cfg,
                                        now_ms=self.now)
        self.assertEqual(sorted(fetched), ["15m", "1d"])
        self.assertEqual(res["skipped_fresh"], 0)


if __name__ == "__main__":
    unittest.main()
