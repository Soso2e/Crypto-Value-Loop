import tempfile
import unittest
from pathlib import Path

from cvl import dashboard, db as dbmod, runner
from tests.test_runner import NOW, breakout_candles, make_cfg


class TestDashboard(unittest.TestCase):
    def test_dashboard_generated_with_key_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp)
            conn = dbmod.connect(Path(tmp) / "test.db")
            dbmod.upsert_candles(conn, breakout_candles())
            runner.run_once(conn, cfg, do_collect=False, now_ms=NOW)
            out = dashboard.generate_dashboard(conn, cfg, Path(tmp) / "dash.html",
                                               now_ms=NOW)
            self.assertTrue(out.exists())
            text = out.read_text(encoding="utf-8")
            for needle in ("A_momentum_breakout", "B_mean_reversion",
                           "C_ma_cross", "証拠収集", "稼働状態", "データ鮮度",
                           "監査ログ", "live-v2"):
                self.assertIn(needle, text)
            conn.close()


if __name__ == "__main__":
    unittest.main()
