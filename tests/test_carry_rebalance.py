"""Cycle #18 tests: F early rebalance (cycle #17 rebalance_early policy,
user-approved 2026-12-21) + live-f1 -> live-f2 carry-over migration.

Policy under test, unchanged from the cycle #17 validation: margin
ratio (posted - unrealised perp loss) / (qty * price) at/below 25%
trims both legs to the qty whose 50% margin equals the margin
remaining, 0.15% fee on trimmed notional deducted from the remaining
margin, reference price reset. Paper-only; no network."""
import json
import tempfile
import unittest
from pathlib import Path

from cvl import carry, cycle17, db as dbmod, runner
from cvl.models import Candle
from tests.test_carry import H, NOW, SYMBOLS, flat_candles, make_cfg


class RebalanceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = make_cfg(self.tmp.name)  # F pinned to live-f1
        self.rc = runner._runner_cfg(self.cfg)
        self.conn = dbmod.connect(Path(self.tmp.name) / "test.db")
        for s in SYMBOLS:
            dbmod.upsert_candles(self.conn, flat_candles(s))  # price 100

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def cycle(self, now_ms=NOW, **kw):
        kw.setdefault("do_collect", False)
        return carry.run_carry_cycle(self.conn, self.cfg, self.rc, now_ms, **kw)

    def spike(self, symbol, price, t=NOW):
        dbmod.upsert_candles(self.conn, [Candle(
            symbol, "15m", t, price, price, price, price,
            1000.0, t + 899999, 5_000_000.0, 100)])

    def position(self, symbol, version="live-f1"):
        return [p for p in carry.open_positions(self.conn, version)
                if p["symbol"] == symbol][0]

    def audit_rows(self, event_type):
        return self.conn.execute(
            "SELECT * FROM audit_log WHERE event_type=? ORDER BY id",
            (event_type,)).fetchall()


class TestEarlyRebalance(RebalanceCase):
    def test_trigger_at_plus_20pct_matches_cycle17_simulation(self):
        s0 = self.cycle()  # 6 positions at price 100, notional 1111.11
        eq_before = s0["equity"]
        pos_before = self.position("BTCUSDT")
        self.spike("BTCUSDT", 120.0)  # +20%: margin ratio exactly 25%
        s = self.cycle(now_ms=NOW + 900000)
        self.assertEqual(len(s["rebalances"]), 1)
        r = s["rebalances"][0]
        self.assertEqual(r["symbol"], "BTCUSDT")
        self.assertAlmostEqual(r["ratio_before"], 0.25, places=4)
        self.assertAlmostEqual(r["ratio_after"], 0.50, places=4)
        # qty share retained equals cycle #17 simulate() on the same path
        sim = cycle17.simulate(100.0, [(NOW, 120.0, 120.0)],
                               "rebalance_early")
        self.assertEqual(sim["actions"], 1)
        self.assertAlmostEqual(r["qty_after"] / r["qty_before"],
                               sim["remaining_qty"], places=9)
        # fee = 0.15% of trimmed notional at the trim price, trimmed
        # qty measured before the fee deduction (cycle17.simulate)
        remaining = pos_before["margin"] - r["qty_before"] * (120.0 - 100.0)
        qty_pre_fee = remaining / (0.5 * 120.0)
        self.assertAlmostEqual(
            r["fee"], 0.0015 * (r["qty_before"] - qty_pre_fee) * 120.0,
            places=4)
        pos = self.position("BTCUSDT")
        self.assertAlmostEqual(pos["qty"], r["qty_after"], places=9)
        self.assertAlmostEqual(pos["notional"], r["qty_after"] * 120.0,
                               places=6)
        self.assertAlmostEqual(pos["margin"], 0.5 * pos["notional"],
                               places=6)
        self.assertAlmostEqual(pos["perp_entry_price"], 120.0, places=6)
        # entry fee / funding history untouched by the trim
        self.assertAlmostEqual(pos["entry_fee"], pos_before["entry_fee"],
                               places=9)
        # equity falls by exactly the trim fee; reconcile stays 0
        self.assertAlmostEqual(s["equity"], eq_before - r["fee"], places=2)
        s2 = self.cycle(now_ms=NOW + 1800000)
        self.assertEqual(s2["rebalances"], [])
        self.assertEqual(s2["reconcile_diff"], 0.0)
        acct = dict(self.conn.execute(
            "SELECT * FROM paper_accounts WHERE strategy=?",
            (carry.STRATEGY,)).fetchone())
        self.assertAlmostEqual(acct["balance"],
                               carry.expected_balance(self.conn, acct),
                               places=6)
        # ledger + audit record the trim with before/after ratios
        rows = self.conn.execute(
            "SELECT * FROM paper_carry_rebalances").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["ratio_before"], 0.25, places=4)
        self.assertAlmostEqual(rows[0]["ratio_after"], 0.50, places=4)
        audits = self.audit_rows("carry_rebalance")
        self.assertEqual(len(audits), 1)
        ctx = json.loads(audits[0]["context_json"])
        self.assertAlmostEqual(ctx["fee"], r["fee"], places=4)

    def test_no_trigger_above_25pct(self):
        self.cycle()
        self.spike("BTCUSDT", 119.0)  # ratio ~26.1% > 25%
        s = self.cycle(now_ms=NOW + 900000)
        self.assertEqual(s["rebalances"], [])
        self.assertAlmostEqual(self.position("BTCUSDT")["qty"],
                               1111.11 / 100.0, places=6)

    def test_second_trigger_after_further_plus_20pct(self):
        self.cycle()
        self.spike("BTCUSDT", 120.0)
        s1 = self.cycle(now_ms=NOW + 900000)
        qty1 = s1["rebalances"][0]["qty_after"]
        self.spike("BTCUSDT", 144.0, t=NOW + 900000)  # +20% from reset
        s2 = self.cycle(now_ms=NOW + 1800000)
        self.assertEqual(len(s2["rebalances"]), 1)
        self.assertAlmostEqual(s2["rebalances"][0]["ratio_before"], 0.25,
                               places=4)
        self.assertLess(s2["rebalances"][0]["qty_after"], qty1)
        s3 = self.cycle(now_ms=NOW + 2700000)
        self.assertEqual(s3["reconcile_diff"], 0.0)
        n = self.conn.execute(
            "SELECT COUNT(*) FROM paper_carry_rebalances").fetchone()[0]
        self.assertEqual(n, 2)

    def test_funding_after_trim_on_reduced_notional(self):
        self.cycle()
        self.spike("BTCUSDT", 120.0)
        s1 = self.cycle(now_ms=NOW + 900000)
        notional_after = self.position("BTCUSDT")["notional"]
        t1 = NOW + 8 * H
        self.conn.execute(
            "INSERT OR IGNORE INTO funding_rates"
            " (source, symbol, settlement_time, rate, fetched_at)"
            " VALUES ('okx','BTCUSDT',?,0.0001,?)", (t1, NOW))
        self.conn.commit()
        s2 = self.cycle(now_ms=t1 + 1000)
        self.assertEqual(s2["settlements"], 1)
        self.assertAlmostEqual(s2["settlement_amount"],
                               round(0.0001 * notional_after, 4), places=4)
        self.assertEqual(s2["reconcile_diff"], 0.0)
        self.assertEqual(s1["rebalance_fee"],
                         s1["rebalances"][0]["fee"])

    def test_past_liquidation_level_skips_and_audits_once(self):
        self.cycle()
        self.spike("BTCUSDT", 160.0)  # +60%: margin remaining < 0
        s = self.cycle(now_ms=NOW + 900000)
        self.assertEqual(s["rebalances"], [])
        self.assertAlmostEqual(self.position("BTCUSDT")["qty"],
                               1111.11 / 100.0, places=6)
        self.assertEqual(len(self.audit_rows("carry_rebalance_skipped")), 1)
        self.assertEqual(len(s["liquidation_warnings"]), 1)
        s2 = self.cycle(now_ms=NOW + 1800000)
        self.assertEqual(s2["rebalances"], [])
        self.assertEqual(len(self.audit_rows("carry_rebalance_skipped")), 1)
        self.assertEqual(s2["reconcile_diff"], 0.0)

    def test_rebalance_runs_while_halted_without_clearing_halt(self):
        self.cycle()
        self.conn.execute(
            "UPDATE paper_accounts SET halted=1,"
            " halt_reason='max_drawdown: test' WHERE strategy=?",
            (carry.STRATEGY,))
        self.conn.commit()
        self.spike("BTCUSDT", 120.0)
        s = self.cycle(now_ms=NOW + 900000)
        self.assertEqual(len(s["rebalances"]), 1)
        self.assertTrue(s["halted"])  # never auto-cleared here


class TestVersionMigration(RebalanceCase):
    def test_live_f1_carried_over_to_live_f2(self):
        self.cycle()  # opens live-f1
        t1 = NOW + 8 * H
        for sym in SYMBOLS:
            self.conn.execute(
                "INSERT OR IGNORE INTO funding_rates"
                " (source, symbol, settlement_time, rate, fetched_at)"
                " VALUES ('okx',?,?,0.0001,?)", (sym, t1, NOW))
        self.conn.commit()
        s1 = self.cycle(now_ms=t1 + 1000)
        self.assertEqual(s1["settlements"], 6)
        bal_before = s1["balance"]
        eq_rows_before = self.conn.execute(
            "SELECT COUNT(*) FROM paper_equity WHERE strategy=?",
            (carry.STRATEGY,)).fetchone()[0]
        # deploy live-f2 (cycle #18 config)
        self.cfg["runner"]["strategy_versions"]["F_funding_carry"] = "live-f2"
        self.rc = runner._runner_cfg(self.cfg)
        s2 = self.cycle(now_ms=t1 + 2000)
        self.assertEqual(s2["version"], "live-f2")
        self.assertEqual(s2["migrated_from"], "live-f1")
        self.assertEqual(s2["entries"], 0)          # no fresh positions
        self.assertEqual(s2["open_positions"], 6)   # carried over
        self.assertAlmostEqual(s2["balance"], bal_before, places=2)
        self.assertEqual(s2["reconcile_diff"], 0.0)
        self.assertAlmostEqual(s2["funding_total"], s1["funding_total"],
                               places=4)
        # no live-f1 account/positions remain; equity history relabelled
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM paper_accounts WHERE strategy=?"
            " AND version='live-f1'", (carry.STRATEGY,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM paper_equity WHERE strategy=?"
            " AND version='live-f2'", (carry.STRATEGY,)).fetchone()[0],
            eq_rows_before + 1)
        audits = self.audit_rows("version_migration")
        self.assertEqual(len(audits), 1)
        ctx = json.loads(audits[0]["context_json"])
        self.assertEqual(ctx["positions"], 6)
        self.assertEqual(ctx["settlements"], 6)
        # second f2 cycle: migration does not re-run, settlements intact
        s3 = self.cycle(now_ms=t1 + 3000)
        self.assertIsNone(s3["migrated_from"])
        self.assertEqual(s3["settlements"], 0)
        self.assertEqual(s3["reconcile_diff"], 0.0)


if __name__ == "__main__":
    unittest.main()
