import tempfile
import unittest
from pathlib import Path

from cvl import db as dbmod
from cvl.models import Candle


class TestAuditAndStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = dbmod.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_candle_upsert_is_idempotent(self):
        c = [Candle("BTCUSDT", "1h", 1000, 1, 2, 0.5, 1.5, 10, 2000, 100.0, 5)]
        self.assertEqual(dbmod.upsert_candles(self.conn, c), 1)
        self.assertEqual(dbmod.upsert_candles(self.conn, c), 0)  # no duplicates
        self.assertEqual(dbmod.stats(self.conn)["candles_total"], 1)

    def test_audit_records_all_decision_types(self):
        for et in ("candidate", "approved", "rejected", "skipped"):
            dbmod.audit(self.conn, et, "BTCUSDT", "1h", "reason", {"k": 1})
        s = dbmod.stats(self.conn)
        self.assertEqual(s["audit_total"], 4)
        types = {r["event_type"] for r in s["audit_by_type"]}
        self.assertEqual(types, {"candidate", "approved", "rejected", "skipped"})

    def test_audit_context_is_stored_as_json(self):
        dbmod.audit(self.conn, "candidate", "ETHUSDT", "1h", "breakout",
                    {"prev_high": 101.0})
        row = self.conn.execute("SELECT context_json FROM audit_log").fetchone()
        self.assertIn("101.0", row[0])


if __name__ == "__main__":
    unittest.main()
