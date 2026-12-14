"""Cycle #11 tests: F_funding_carry accounting (spec acceptance criteria:
settlement idempotency, reconcile diff 0, fetch-failure skip, halt
connection). Paper-only; no network (fetcher is injected)."""
import tempfile
import unittest
import urllib.error
from pathlib import Path

from cvl import carry, db as dbmod, runner
from cvl.models import Candle

H = 3600000
NOW = 1_700_000_000_000  # 2023-11-14T22:13:20Z
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]


def make_cfg(root: str) -> dict:
    return {
        "_project_root": root,
        "symbols": list(SYMBOLS), "intervals": ["15m", "1h"],
        "request_sleep_sec": 0,
        "risk": {"max_position_fraction": 0.25, "max_slippage_pct": 0.019,
                 "max_volatility_pct": 0.12, "min_avg_quote_volume": 1.0,
                 "risk_fraction_per_trade": 0.02, "volatility_lookback": 24},
        "backtest": {"fee_rate": 0.001, "min_slippage_pct": 0.0005,
                     "max_hold_bars": {"1h": 48, "15m": 96}},
        "paper": {"initial_balance_usdt": 10000.0},
        "runner": {"gate_version": "v2", "initial_balance_usdt": 10000.0,
                   "daily_loss_limit_pct": 0.03, "max_drawdown_pct": 0.10,
                   "killswitch_file": "KILLSWITCH",
                   "max_consecutive_collect_failures": 3,
                   "stale_multiplier": 100000,
                   "strategy_versions": {"F_funding_carry": "live-f1"},
                   "strategy_max_drawdown_pct": {"F_funding_carry": 0.10}},
    }


def flat_candles(symbol: str, price: float = 100.0, n: int = 80):
    base = NOW - n * 900000
    return [Candle(symbol, "15m", base + i * 900000, price, price, price,
                   price, 1000.0, base + i * 900000 + 899999,
                   5_000_000.0, 100) for i in range(n)]


class CarryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = make_cfg(self.tmp.name)
        self.rc = runner._runner_cfg(self.cfg)
        self.conn = dbmod.connect(Path(self.tmp.name) / "test.db")
        for s in SYMBOLS:
            dbmod.upsert_candles(self.conn, flat_candles(s))

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def cycle(self, now_ms=NOW, **kw):
        kw.setdefault("do_collect", False)
        return carry.run_carry_cycle(self.conn, self.cfg, self.rc, now_ms, **kw)

    def account(self):
        return dict(self.conn.execute(
            "SELECT * FROM paper_accounts WHERE strategy=?",
            (carry.STRATEGY,)).fetchone())

    def insert_rate(self, symbol, settlement_time, rate):
        self.conn.execute(
            "INSERT OR IGNORE INTO funding_rates"
            " (source, symbol, settlement_time, rate, fetched_at)"
            " VALUES ('okx',?,?,?,?)", (symbol, settlement_time, rate, NOW))
        self.conn.commit()


class TestCarryEntry(CarryCase):
    def test_opens_six_positions_equal_weight(self):
        s = self.cycle()
        self.assertEqual(s["entries"], 6)
        self.assertEqual(s["open_positions"], 6)
        self.assertEqual(s["version"], "live-f1")
        pos = carry.open_positions(self.conn, "live-f1")
        for p in pos:
            # capital 10,000 / 1.5 / 6 symbols (cycle #10 conditions)
            self.assertAlmostEqual(p["notional"], 1111.11, places=2)
            self.assertAlmostEqual(p["margin"], 555.555, places=3)
            self.assertAlmostEqual(p["entry_fee"], 1.6667, places=4)
        # cash = 10,000 - 6*(notional + entry_fee); margin earmarked in cash
        self.assertAlmostEqual(s["balance"], 10000 - 6 * (1111.11 + 1.6667),
                               places=2)
        # equity at entry = capital - fees only (price PnL cancels)
        self.assertAlmostEqual(s["equity"], 10000 - 6 * 1.6667, places=2)
        self.assertEqual(s["reconcile_diff"], 0.0)

    def test_rerun_opens_no_duplicates(self):
        self.cycle()
        s2 = self.cycle(now_ms=NOW + 900000)
        self.assertEqual(s2["entries"], 0)
        self.assertEqual(s2["open_positions"], 6)
        self.assertEqual(s2["reconcile_diff"], 0.0)

    def test_killswitch_blocks_entry_via_run_once(self):
        (Path(self.tmp.name) / "KILLSWITCH").write_text("stop",
                                                         encoding="utf-8")
        s = runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        self.assertEqual(s["entries"], 0)
        self.assertEqual(s["strategies"]["F_funding_carry"]["open_positions"], 0)


class TestCarrySettlement(CarryCase):
    def test_settlement_credits_and_is_idempotent(self):
        self.cycle()  # opens at NOW
        t1 = NOW + 8 * H
        for sym in SYMBOLS:
            self.insert_rate(sym, t1, 0.0001)
        s = self.cycle(now_ms=t1 + 1000)
        self.assertEqual(s["settlements"], 6)
        self.assertAlmostEqual(s["settlement_amount"], 6 * 0.1111, places=4)
        bal = self.account()["balance"]
        # second cycle: same settlements must NOT be booked again
        s2 = self.cycle(now_ms=t1 + 2000)
        self.assertEqual(s2["settlements"], 0)
        self.assertAlmostEqual(self.account()["balance"], bal, places=6)
        self.assertEqual(s2["reconcile_diff"], 0.0)
        # ledger identity holds exactly
        acct = self.account()
        self.assertAlmostEqual(acct["balance"],
                               carry.expected_balance(self.conn, acct),
                               places=6)

    def test_settlement_before_entry_not_credited(self):
        for sym in SYMBOLS:
            self.insert_rate(sym, NOW - H, 0.001)  # before entry
            self.insert_rate(sym, NOW, 0.001)      # exactly at entry
        self.cycle()
        s = self.cycle(now_ms=NOW + H)
        self.assertEqual(s["settlements"], 0)

    def test_negative_funding_debits(self):
        self.cycle()
        t1 = NOW + 8 * H
        for sym in SYMBOLS:
            self.insert_rate(sym, t1, -0.0002)
        s = self.cycle(now_ms=t1 + 1000)
        self.assertAlmostEqual(s["settlement_amount"], -6 * 0.2222, places=4)
        self.assertEqual(s["reconcile_diff"], 0.0)

    def test_fetch_failure_skips_that_symbol(self):
        self.cycle()
        t1 = NOW + 8 * H
        for sym in SYMBOLS:
            self.insert_rate(sym, t1, 0.0001)

        def fetcher(symbol):
            if symbol == "BTCUSDT":
                raise urllib.error.URLError("simulated outage")
            return [(t1, 0.0001)]

        s = carry.run_carry_cycle(self.conn, self.cfg, self.rc, t1 + 1000,
                                  do_collect=True, fetcher=fetcher)
        self.assertIn("BTCUSDT", s["collect_errors"])
        self.assertEqual(s["settlements"], 5)  # BTC skipped, not guessed
        n = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log"
            " WHERE event_type='funding_collect_error'").fetchone()[0]
        self.assertEqual(n, 1)
        # next cycle with healthy fetch: BTC settlement lands (idempotent)
        s2 = carry.run_carry_cycle(self.conn, self.cfg, self.rc, t1 + 2000,
                                   do_collect=True,
                                   fetcher=lambda sym: [(t1, 0.0001)])
        self.assertEqual(s2["settlements"], 1)
        self.assertEqual(s2["reconcile_diff"], 0.0)


class TestCarryRisk(CarryCase):
    def test_max_drawdown_halt_at_10pct(self):
        self.cycle()
        acct = self.account()
        eq = carry.equity(self.conn, acct)
        # peak far above equity, day_start == equity: only DD rule can fire
        self.conn.execute(
            "UPDATE paper_accounts SET peak_balance=?, day_start_balance=?"
            " WHERE strategy=?", (eq / 0.85, eq, carry.STRATEGY))
        self.conn.commit()
        s = self.cycle(now_ms=NOW + 900000)
        self.assertTrue(s["halted"])
        self.assertIn("max_drawdown", s["halt_reason"])
        self.assertIn("limit=10%", s["halt_reason"])

    def test_daily_loss_halt_and_rollover_clear(self):
        self.cycle()
        acct = self.account()
        eq = carry.equity(self.conn, acct)
        self.conn.execute(
            "UPDATE paper_accounts SET day_start_balance=?"
            " WHERE strategy=?", (eq / 0.95, carry.STRATEGY))
        self.conn.commit()
        s = self.cycle(now_ms=NOW + 900000)
        self.assertTrue(s["halted"])
        self.assertIn("daily_loss_limit", s["halt_reason"])
        # next UTC day: auto-clears (same semantics as A-E)
        s2 = self.cycle(now_ms=NOW + 24 * H)
        self.assertFalse(s2["halted"])

    def test_liquidation_warning_once_per_breach(self):
        self.cycle()
        # BTC +50%: perp short loss = 50% of notional = 100% of margin
        spike = Candle("BTCUSDT", "15m", NOW, 150.0, 150.0, 150.0, 150.0,
                       1000.0, NOW + 899999, 5_000_000.0, 100)
        dbmod.upsert_candles(self.conn, [spike])
        s = self.cycle(now_ms=NOW + 900000)
        self.assertEqual(len(s["liquidation_warnings"]), 1)
        self.assertEqual(s["liquidation_warnings"][0]["symbol"], "BTCUSDT")
        n = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log"
            " WHERE event_type='liquidation_warning'").fetchone()[0]
        self.assertEqual(n, 1)
        # still breached next cycle: warned in summary, not re-audited
        s2 = self.cycle(now_ms=NOW + 1800000)
        self.assertEqual(len(s2["liquidation_warnings"]), 1)
        n = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log"
            " WHERE event_type='liquidation_warning'").fetchone()[0]
        self.assertEqual(n, 1)
        # equity unchanged by the spike: spot gain offsets perp loss
        self.assertAlmostEqual(s2["equity"], 10000 - 6 * 1.6667, places=2)


class TestCarryParsing(unittest.TestCase):
    def test_parse_okx_history(self):
        raw = {"code": "0", "msg": "", "data": [
            {"instId": "BTC-USDT-SWAP", "fundingTime": "1797235200000",
             "fundingRate": "-0.0000013937952041",
             "realizedRate": "-0.0000013937952041"}]}
        rows = carry.parse_funding_history(raw, "BTCUSDT")
        self.assertEqual(rows, [(1797235200000, -0.0000013937952041)])

    def test_parse_error_shape_raises(self):
        with self.assertRaises(urllib.error.URLError):
            carry.parse_funding_history(
                {"code": "51001", "msg": "bad instId"}, "BTCUSDT")
        with self.assertRaises(urllib.error.URLError):
            carry.parse_funding_history(["not", "a", "dict"], "BTCUSDT")

    def test_okx_inst_id(self):
        self.assertEqual(carry.okx_inst_id("BTCUSDT"), "BTC-USDT-SWAP")
        self.assertEqual(carry.okx_inst_id("DOGEUSDT"), "DOGE-USDT-SWAP")


class TestCarryRunOnceIntegration(CarryCase):
    def test_run_once_includes_f(self):
        s = runner.run_once(self.conn, self.cfg, do_collect=False, now_ms=NOW)
        self.assertIn("F_funding_carry", s["strategies"])
        self.assertEqual(s["versions"]["F_funding_carry"], "live-f1")
        self.assertEqual(s["carry"]["open_positions"], 6)
        self.assertEqual(s["carry"]["reconcile_diff"], 0.0)
        self.assertGreaterEqual(s["entries"], 6)


if __name__ == "__main__":
    unittest.main()
