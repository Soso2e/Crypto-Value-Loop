"""Cycle #29: B simultaneous-batch cap + A volume-drop ratio."""
import unittest

from cvl.cycle29 import (A_VOLUME_DROP_RATIO, B_BATCH_CAP,
                         apply_batch_cap)
from cvl.strategies import MomentumBreakout


def trade(entry_time, symbol, interval="15m"):
    return {"entry_time": entry_time, "symbol": symbol,
            "interval": interval, "exit_time": entry_time + 1,
            "net_pnl": 0.0}


class TestBatchCap(unittest.TestCase):
    def test_at_most_two_per_entry_time(self):
        trades = [trade(1000, s) for s in
                  ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT")]
        trades += [trade(2000, "BTCUSDT")]
        accepted = apply_batch_cap(trades, B_BATCH_CAP)
        self.assertEqual([t["symbol"] for t in accepted],
                         ["BTCUSDT", "ETHUSDT", "BTCUSDT"])

    def test_order_is_symbol_within_batch(self):
        trades = [trade(1000, s) for s in
                  ("XRPUSDT", "SOLUSDT", "ETHUSDT", "BTCUSDT")]
        accepted = apply_batch_cap(trades, B_BATCH_CAP)
        self.assertEqual([t["symbol"] for t in accepted],
                         ["BTCUSDT", "ETHUSDT"])

    def test_constant_is_two(self):
        self.assertEqual(B_BATCH_CAP, 2)


class TestVolumeDropRatio(unittest.TestCase):
    def test_variant_ratio_is_0_6_and_baseline_0_4(self):
        self.assertEqual(A_VOLUME_DROP_RATIO, 0.6)
        self.assertEqual(
            MomentumBreakout.exit_cfg["volume_drop_ratio"], 0.4)


if __name__ == "__main__":
    unittest.main()


class TestRunnerBatchCap(unittest.TestCase):
    def test_two_entries_per_cycle_and_same_candle_memory(self):
        import tempfile
        from pathlib import Path
        from cvl import db as dbmod, runner
        from cvl.models import Candle
        from tests.test_runner import NOW, H, make_cfg
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp)
            symbols = ["AAAUSDT", "BBBUSDT", "CCCUSDT", "DDDUSDT"]
            cfg["symbols"] = symbols
            cfg["runner"]["strategy_batch_cap"] = {
                "B_mean_reversion": B_BATCH_CAP}
            cfg["runner"]["strategy_same_symbol_dedup"] = {
                "B_mean_reversion": True}
            cfg["runner"]["strategy_versions"] = {
                "B_mean_reversion": "live-v4"}
            conn = dbmod.connect(Path(tmp) / "test.db")
            for sym in symbols:
                candles = []
                base = NOW - 80 * H
                for i in range(80):
                    close = 90.0 if i == 79 else 100.0
                    candles.append(Candle(
                        sym, "1h", base + i * H, close, close + 0.5,
                        close - 0.5, close, 1000.0,
                        base + i * H + H - 1, 5_000_000.0, 100))
                dbmod.upsert_candles(conn, candles)
            runner.run_once(conn, cfg, do_collect=False, now_ms=NOW)
            n_open = conn.execute(
                "SELECT COUNT(*) FROM paper_positions WHERE "
                "strategy='B_mean_reversion' AND status='open'"
            ).fetchone()[0]
            self.assertEqual(n_open, 2)
            n_rej = conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE "
                "event_type='rejected' AND reason LIKE "
                "'B_mean_reversion batch_cap%'").fetchone()[0]
            self.assertEqual(n_rej, 2)
            # Same closed bars next cycle: blocked signals must not
            # enter late off the same candle.
            runner.run_once(conn, cfg, do_collect=False, now_ms=NOW)
            n_open2 = conn.execute(
                "SELECT COUNT(*) FROM paper_positions WHERE "
                "strategy='B_mean_reversion' AND status='open'"
            ).fetchone()[0]
            self.assertEqual(n_open2, 2)
            n_skip = conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE reason LIKE "
                "'%batch_cap_same_candle_skip%'").fetchone()[0]
            self.assertGreaterEqual(n_skip, 2)
            conn.close()
