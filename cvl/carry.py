"""F_funding_carry: delta-neutral funding carry, paper-only (cycle #11;
early rebalance added cycle #18).

Approved by the user 2026-12-15 00:28 JST per
~/workspace/proactivity/crypto-value-loop/carry-f-implementation-spec-2026-12-15.md
(spec is authoritative; this module implements it without deviation).
Early rebalance approved by the user 2026-12-21, implementing the
cycle #17 `rebalance_early` policy exactly as validated (see
rebalance_early below); live version live-f1 -> live-f2 with the
existing account, positions and settlement ledger carried over.

Strategy (identical conditions to the cycle #10 validation, which passed
all 4 pre-registered criteria: always-on test +1,234.52, annualised
3.42%, max DD 0.365%): spot long + perp short at equal notional on all
6 symbols, held continuously, collect funding every 8h settlement.
Capital 10,000; total notional = capital / 1.5 (spot fully funded +
perp margin at 50% of notional), split equally across symbols. Fees
0.3% of notional per round trip (spot 0.1% + perp 0.05% per side),
booked at entry (and exit, if ever closed). The conditional variant
from cycle #10 is NOT used (it lost to always-on on test).

Accounting identity (mirrors runner.expected_balance; the ledger is the
source of truth and reconcile repairs any drift):

    balance = initial
              + SUM(net_pnl of closed carry positions)
              - SUM(notional + entry_fee of open carry positions)
              + SUM(funding settlement amounts)
              - SUM(early-rebalance trim fees)

The perp margin (50% of notional) stays earmarked inside the cash
balance rather than being deducted, so equity is:

    equity = balance + SUM(spot qty * px + perp unrealised PnL)
    perp unrealised PnL = qty * (perp_entry_price - px)   (short leg)

Both legs are marked at the latest Binance spot close (no perp price
feed is collected), so basis is modelled as zero and price PnL cancels
exactly -- the same model limit as cycle #10, stated plainly: real
basis movement and margin top-ups are NOT modelled. Liquidation is
only partly modelled: cycle #16 showed 27.2% of test entry cohorts
reach the +50% liquidation level within 90 days at 50% isolated
margin, and cycle #17 validated an early-rebalance policy (trim both
legs when the margin ratio falls to 25%, restoring 50%; test
liquidation share 2.0%, train 12.3% -- train criterion failed, so
this is forward observation, not a guarantee). Cycle #18 implements
that policy in the 15-minute runner cycle (the validation acted
once daily at the close; checking every cycle can only act earlier,
never later, at the same trigger). A price jump past the liquidation
level between cycles still cannot be trimmed away and is audited as
such. The liquidation-distance warning below (unrealised perp loss
> 80% of margin) remains as an observation device. Yield was already
decaying in cycle #10 (train 7.03%/yr
-> test 3.42%/yr) and live OKX rates at deployment were ~zero to
negative: this deployment collects forward evidence, it is not a
profitability claim.

Funding data: OKX public API (cycle #10 route measurement: OKX and
Hyperliquid reachable from this VM, Binance fapi / Bybit geo-blocked;
Hyperliquid has no BNB so OKX is the primary route). Settled rates
only -- the upcoming period's indicative rate is never booked. If a
symbol's fetch fails, the failure is audited and that symbol's
settlement is skipped for the cycle (never guessed); the idempotent
settlement ledger credits it on a later cycle once data arrives.

Risk devices: same halt machinery as the other strategies (daily loss
3% auto-clears on UTC day rollover; max-drawdown halt is manual-clear
only), with F's DD limit at 10% via
runner.strategy_max_drawdown_pct -- stricter than E's 30% because
"does not crash" is F's reason to exist. Kill switch / anomaly blocks
new entries; settlements and warnings always run.

No order code exists here. Paper only.
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.error
from datetime import datetime, timezone

from . import db as dbmod
from .collector import USER_AGENT

STRATEGY = "F_funding_carry"
DEFAULT_VERSION = "live-f2"   # cycle #18: early rebalance (was live-f1)
LEGACY_VERSION = "live-f1"    # carried over into live-f2, never restarted
SOURCE = "okx"
OKX_BASE = "https://www.okx.com"
HISTORY_LIMIT = 100  # ~33 days of 8h settlements; covers runner downtime

CAPITAL_PER_NOTIONAL = 1.5   # cycle #10: capital = 1.5x total notional
MARGIN_FRACTION = 0.5        # perp margin = 50% of notional
ENTRY_FEE_RATE = 0.0015      # spot 0.1% + perp 0.05%, per side
EXIT_FEE_RATE = 0.0015
LIQUIDATION_WARN_FRACTION = 0.8  # warn when perp loss > 80% of margin
# Cycle #17 rebalance_early, implemented unchanged in cycle #18:
REBALANCE_TRIGGER_RATIO = 0.25   # margin ratio at/below -> trim both legs
REBALANCE_TARGET_RATIO = 0.50    # margin ratio restored by the trim
REBALANCE_FEE_RATE = 0.0015      # 0.15% of trimmed notional (entry-fee rate)


def carry_version(rc: dict) -> str:
    overrides = rc.get("strategy_versions") or {}
    return str(overrides.get(STRATEGY, DEFAULT_VERSION))


def okx_inst_id(symbol: str) -> str:
    """BTCUSDT -> BTC-USDT-SWAP (all 6 roster symbols are USDT pairs)."""
    if symbol.endswith("USDT"):
        return f"{symbol[:-4]}-USDT-SWAP"
    return f"{symbol}-SWAP"


def parse_funding_history(raw, symbol: str) -> list[tuple[int, float]]:
    """Parse an OKX funding-rate-history payload into settled rates.

    Returns [(settlement_time_ms, rate), ...]. Only settled rows are
    returned (realizedRate); malformed payloads raise URLError with the
    API's own code/msg, same discipline as collector.parse_klines.
    """
    if not isinstance(raw, dict) or str(raw.get("code")) != "0":
        if isinstance(raw, dict):
            raise urllib.error.URLError(
                f"okx error code={raw.get('code')} msg={raw.get('msg')}")
        raise urllib.error.URLError(
            f"unexpected okx payload type: {type(raw).__name__}")
    out: list[tuple[int, float]] = []
    for row in raw.get("data") or []:
        rate = row.get("realizedRate") or row.get("fundingRate")
        if rate in (None, "") or not row.get("fundingTime"):
            continue
        out.append((int(row["fundingTime"]), float(rate)))
    return out


def fetch_funding_history(symbol: str, timeout: float = 20.0,
                          limit: int = HISTORY_LIMIT) -> list[tuple[int, float]]:
    """Fetch settled funding history via curl (same proxy reasoning as
    collector.fetch_klines: urllib stalls under guest systemd)."""
    url = (f"{OKX_BASE}/api/v5/public/funding-rate-history"
           f"?instId={okx_inst_id(symbol)}&limit={int(limit)}")
    try:
        proc = subprocess.run(
            ["curl", "-sS", "-A", USER_AGENT, "--max-time", str(int(timeout)), url],
            capture_output=True, timeout=timeout + 5, check=False)
    except (subprocess.TimeoutExpired, OSError) as e:
        raise urllib.error.URLError(f"curl failed: {e}") from e
    if proc.returncode != 0:
        raise urllib.error.URLError(
            f"curl rc={proc.returncode}: "
            f"{proc.stderr.decode('utf-8', 'replace').strip()[:200]}")
    raw = json.loads(proc.stdout.decode("utf-8"))
    return parse_funding_history(raw, symbol)


def collect_funding(conn, cfg: dict, now_ms: int, fetcher=None) -> dict:
    """Collect settled OKX funding rates for all symbols (idempotent
    upsert). Returns {symbol: error_str_or_None}. A failed symbol is
    audited and reported so the caller skips its settlement this cycle.
    """
    fetch = fetcher or fetch_funding_history
    results: dict[str, str | None] = {}
    for symbol in cfg["symbols"]:
        try:
            rows = fetch(symbol)
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            results[symbol] = str(e)
            dbmod.audit(conn, "funding_collect_error", symbol, None,
                        f"{STRATEGY} {e}", {"strategy": STRATEGY})
            continue
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO funding_rates"
            " (source, symbol, settlement_time, rate, fetched_at)"
            " VALUES (?,?,?,?,?)",
            [(SOURCE, symbol, t, r, now_ms) for t, r in rows])
        conn.commit()
        new = conn.total_changes - before
        results[symbol] = None
        dbmod.audit(conn, "funding_collect", symbol, None,
                    f"fetched={len(rows)} new={new}",
                    {"fetched": len(rows), "new": new})
        time.sleep(float(cfg.get("request_sleep_sec", 0.25)))
    return results


# --- account helpers (duplicated from runner to keep modules decoupled;
# runner imports this module, so importing runner here would cycle) ------

def _ensure_account(conn, version: str, initial_balance: float,
                    now_ms: int) -> dict:
    row = conn.execute(
        "SELECT * FROM paper_accounts WHERE strategy=? AND version=?",
        (STRATEGY, version)).fetchone()
    if row is None:
        today = datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        conn.execute(
            "INSERT INTO paper_accounts (strategy, version, balance,"
            " initial_balance, peak_balance, day_key, day_start_balance,"
            " halted, halt_reason, updated_at) VALUES (?,?,?,?,?,?,?,0,NULL,?)",
            (STRATEGY, version, initial_balance, initial_balance,
             initial_balance, today, initial_balance, now_ms))
        conn.commit()
        row = conn.execute(
            "SELECT * FROM paper_accounts WHERE strategy=? AND version=?",
            (STRATEGY, version)).fetchone()
    return dict(row)


def _save_account(conn, acct: dict, now_ms: int, commit: bool = True) -> None:
    conn.execute(
        "UPDATE paper_accounts SET balance=?, peak_balance=?, day_key=?,"
        " day_start_balance=?, halted=?, halt_reason=?, updated_at=?"
        " WHERE strategy=? AND version=?",
        (acct["balance"], acct["peak_balance"], acct["day_key"],
         acct["day_start_balance"], int(bool(acct["halted"])),
         acct["halt_reason"], now_ms, acct["strategy"], acct["version"]))
    if commit:
        conn.commit()


def _get_state(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM runner_state WHERE key=?",
                       (key,)).fetchone()
    return row[0] if row else default


def _set_state(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO runner_state (key, value) VALUES (?,?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    conn.commit()


def _migrate_legacy_version(conn, version: str, now_ms: int) -> bool:
    """Cycle #18: carry the live-f1 account into live-f2 in place.

    The user approved adding early rebalance to the running F, not a
    fresh account: balance, open positions, the funding settlement
    ledger (keyed by position_id) and equity history all carry over;
    only the version label changes. Runs once, only when the target
    version has no account yet and the legacy one exists. Audit-log
    history keeps its original live-f1 context."""
    if version == LEGACY_VERSION:
        return False
    target = conn.execute(
        "SELECT 1 FROM paper_accounts WHERE strategy=? AND version=?",
        (STRATEGY, version)).fetchone()
    legacy = conn.execute(
        "SELECT balance FROM paper_accounts WHERE strategy=? AND version=?",
        (STRATEGY, LEGACY_VERSION)).fetchone()
    if target is not None or legacy is None:
        return False
    n_pos = conn.execute(
        "SELECT COUNT(*) FROM paper_carry_positions"
        " WHERE strategy=? AND version=?",
        (STRATEGY, LEGACY_VERSION)).fetchone()[0]
    n_settle = conn.execute(
        "SELECT COUNT(*) FROM paper_funding_settlements s"
        " JOIN paper_carry_positions p ON p.id = s.position_id"
        " WHERE p.strategy=? AND p.version=?",
        (STRATEGY, LEGACY_VERSION)).fetchone()[0]
    for table in ("paper_accounts", "paper_carry_positions", "paper_equity"):
        conn.execute(
            f"UPDATE {table} SET version=? WHERE strategy=? AND version=?",
            (version, STRATEGY, LEGACY_VERSION))
    dbmod.audit(conn, "version_migration", None, None,
                f"{STRATEGY} {LEGACY_VERSION} -> {version} "
                f"(early rebalance, cycle #18; account/positions/"
                f"settlements carried over)",
                {"strategy": STRATEGY, "from_version": LEGACY_VERSION,
                 "to_version": version,
                 "balance": round(float(legacy[0]), 4),
                 "positions": int(n_pos), "settlements": int(n_settle)})
    return True


def open_positions(conn, version: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM paper_carry_positions WHERE strategy=? AND version=?"
        " AND status='open' ORDER BY id", (STRATEGY, version))]


def latest_price(conn, symbol: str) -> float | None:
    for interval in ("15m", "1h", "1d"):
        row = conn.execute(
            "SELECT close FROM candles WHERE symbol=? AND interval=?"
            " ORDER BY open_time DESC LIMIT 1", (symbol, interval)).fetchone()
        if row is not None:
            return float(row[0])
    return None


def expected_balance(conn, acct: dict) -> float:
    """Ledger-implied cash balance (see module docstring identity)."""
    closed = conn.execute(
        "SELECT COALESCE(SUM(net_pnl), 0) FROM paper_carry_positions"
        " WHERE strategy=? AND version=? AND status='closed'",
        (acct["strategy"], acct["version"])).fetchone()[0]
    open_cost = conn.execute(
        "SELECT COALESCE(SUM(notional + entry_fee), 0)"
        " FROM paper_carry_positions"
        " WHERE strategy=? AND version=? AND status='open'",
        (acct["strategy"], acct["version"])).fetchone()[0]
    settlements = conn.execute(
        "SELECT COALESCE(SUM(s.amount), 0) FROM paper_funding_settlements s"
        " JOIN paper_carry_positions p ON p.id = s.position_id"
        " WHERE p.strategy=? AND p.version=?",
        (acct["strategy"], acct["version"])).fetchone()[0]
    rebalance_fees = conn.execute(
        "SELECT COALESCE(SUM(r.fee), 0) FROM paper_carry_rebalances r"
        " JOIN paper_carry_positions p ON p.id = r.position_id"
        " WHERE p.strategy=? AND p.version=?",
        (acct["strategy"], acct["version"])).fetchone()[0]
    return (float(acct["initial_balance"]) + float(closed)
            - float(open_cost) + float(settlements)
            - float(rebalance_fees))


def reconcile_account(conn, acct: dict, now_ms: int,
                      epsilon: float = 0.01) -> float:
    """Same defence-in-depth as runner.reconcile_account, carry formula."""
    expected = expected_balance(conn, acct)
    diff = expected - float(acct["balance"])
    if abs(diff) <= epsilon:
        return 0.0
    old = float(acct["balance"])
    acct["balance"] = expected
    _save_account(conn, acct, now_ms, commit=False)
    dbmod.audit(conn, "reconcile_correction", None, None,
                f"{acct['strategy']} balance {old:.2f} -> {expected:.2f} "
                f"(diff {diff:+.2f})",
                {"strategy": acct["strategy"], "version": acct["version"],
                 "old_balance": round(old, 4),
                 "expected_balance": round(expected, 4),
                 "diff": round(diff, 4)})
    return diff


def equity(conn, acct: dict) -> float:
    """Cash + spot market value + perp unrealised PnL (basis modelled 0;
    unsettled funding excluded until booked, per spec)."""
    eq = float(acct["balance"])
    for pos in open_positions(conn, acct["version"]):
        px = latest_price(conn, pos["symbol"])
        if px is None:
            px = float(pos["spot_entry_price"])
        eq += pos["qty"] * px + pos["qty"] * (pos["perp_entry_price"] - px)
    return eq


def _open_missing_positions(conn, cfg: dict, acct: dict, now_ms: int) -> int:
    """Open the always-on two-leg position for every symbol that lacks
    one. Notional per symbol = initial / 1.5 / n_symbols (cycle #10
    conditions). Returns positions opened."""
    symbols = list(cfg["symbols"])
    have = {p["symbol"] for p in open_positions(conn, acct["version"])}
    notional = round(float(acct["initial_balance"])
                     / CAPITAL_PER_NOTIONAL / len(symbols), 2)
    opened = 0
    for symbol in symbols:
        if symbol in have:
            continue
        px = latest_price(conn, symbol)
        if px is None or px <= 0:
            dbmod.audit(conn, "skipped", symbol, None,
                        f"{STRATEGY} no_price_for_entry",
                        {"strategy": STRATEGY, "version": acct["version"]})
            continue
        qty = notional / px
        margin = round(notional * MARGIN_FRACTION, 4)
        entry_fee = round(notional * ENTRY_FEE_RATE, 4)
        if notional + entry_fee > float(acct["balance"]):
            dbmod.audit(conn, "rejected", symbol, None,
                        f"{STRATEGY} insufficient_balance",
                        {"strategy": STRATEGY, "version": acct["version"]})
            continue
        try:
            cur = conn.execute(
                "INSERT INTO paper_carry_positions (strategy, version,"
                " symbol, status, notional, qty, spot_entry_price,"
                " perp_entry_price, margin, entry_fee, entry_time)"
                " VALUES (?,?,?,'open',?,?,?,?,?,?,?)",
                (STRATEGY, acct["version"], symbol, notional, qty,
                 round(px, 6), round(px, 6), margin, entry_fee, now_ms))
            # Atomic fill: position row + cash deduction in one
            # transaction (dbmod.audit below commits), same as runner.
            acct["balance"] -= notional + entry_fee
            _save_account(conn, acct, now_ms, commit=False)
        except Exception:
            conn.rollback()
            dbmod.audit(conn, "skipped", symbol, None,
                        f"{STRATEGY} duplicate_entry_idempotent_skip",
                        {"strategy": STRATEGY, "version": acct["version"]})
            continue
        opened += 1
        dbmod.audit(conn, "paper_entry", symbol, None,
                    f"{STRATEGY} carry notional={notional:.2f} px={px:.4f}",
                    {"strategy": STRATEGY, "version": acct["version"],
                     "position_id": int(cur.lastrowid),
                     "notional": notional, "margin": margin,
                     "entry_fee": entry_fee, "entry_price": round(px, 6)})
    return opened


def settle_funding(conn, acct: dict, now_ms: int,
                   skip_symbols: set[str] | None = None) -> tuple[int, float]:
    """Book every settled funding payment owed to open positions.

    A settlement is owed when settlement_time > entry_time (position was
    held into the settlement) and <= now, and the settled rate is in
    funding_rates. The (position_id, settlement_time) primary key makes
    booking idempotent. Symbols whose fetch failed this cycle are
    skipped entirely (spec: never guess). Returns (count, total)."""
    skip = skip_symbols or set()
    count, total = 0, 0.0
    for pos in open_positions(conn, acct["version"]):
        if pos["symbol"] in skip:
            continue
        rows = conn.execute(
            "SELECT fr.settlement_time, fr.rate FROM funding_rates fr"
            " WHERE fr.source=? AND fr.symbol=?"
            " AND fr.settlement_time > ? AND fr.settlement_time <= ?"
            " AND NOT EXISTS (SELECT 1 FROM paper_funding_settlements s"
            "   WHERE s.position_id=? AND s.settlement_time=fr.settlement_time)"
            " ORDER BY fr.settlement_time",
            (SOURCE, pos["symbol"], pos["entry_time"], now_ms,
             pos["id"])).fetchall()
        for settlement_time, rate in rows:
            amount = round(float(rate) * float(pos["notional"]), 4)
            conn.execute(
                "INSERT INTO paper_funding_settlements"
                " (position_id, settlement_time, rate, amount, credited_at)"
                " VALUES (?,?,?,?,?)",
                (pos["id"], int(settlement_time), float(rate), amount, now_ms))
            conn.execute(
                "UPDATE paper_carry_positions"
                " SET funding_received = funding_received + ? WHERE id=?",
                (amount, pos["id"]))
            acct["balance"] += amount
            _save_account(conn, acct, now_ms, commit=False)
            dbmod.audit(conn, "funding_settlement", pos["symbol"], None,
                        f"{STRATEGY} rate={float(rate):.6f} amount={amount:.4f}",
                        {"strategy": STRATEGY, "version": acct["version"],
                         "position_id": pos["id"],
                         "settlement_time": int(settlement_time),
                         "rate": float(rate), "amount": amount})
            count += 1
            total += amount
    return count, round(total, 4)


def rebalance_early(conn, acct: dict, now_ms: int) -> list[dict]:
    """Cycle #17 `rebalance_early`, implemented unchanged (cycle #18,
    user-approved 2026-12-21).

    Validated policy: when a position's margin ratio
    (posted margin - unrealised perp loss) / (qty * price) falls to
    25% -- half the 50% margin consumed, price +20% from the last
    reset -- trim BOTH legs proportionally to the qty whose 50%
    margin equals the margin remaining, charging 0.15% on the trimmed
    notional (deducted from the remaining margin, as in the
    simulation), and reset the reference price. No external cash.
    Cycle #17 acted once daily at the close; live checks every
    15-minute runner cycle at the same trigger, so action is earlier
    or equal, never later. Test liquidation share was 2.0% (train
    12.3%, criterion failed): forward observation, not a guarantee.

    Accounting: balance moves by notional_before - notional_after -
    fee, so equity falls by exactly the fee (legs cancel) and the
    ledger identity in expected_balance holds with the trim fee as
    its only new term. Runs even while halted / kill-switched: it is
    risk reduction, like exits and settlements. If the price has
    already jumped past the liquidation level (margin remaining
    <= 0 after fee) no trim can restore the ratio; the position is
    left untouched and the skip is audited once per breach."""
    done = []
    for pos in open_positions(conn, acct["version"]):
        px = latest_price(conn, pos["symbol"])
        if px is None or px <= 0 or pos["qty"] <= 0:
            continue
        qty_before = float(pos["qty"])
        remaining = float(pos["margin"]) - qty_before * (
            px - float(pos["perp_entry_price"]))
        ratio_before = remaining / (qty_before * px)
        flag_key = f"carry_rebalance_skip_{pos['id']}"
        if ratio_before > REBALANCE_TRIGGER_RATIO + 1e-12:
            if _get_state(conn, flag_key, "") == "1":
                _set_state(conn, flag_key, "")
            continue
        qty_pre_fee = remaining / (REBALANCE_TARGET_RATIO * px)
        fee = REBALANCE_FEE_RATE * (qty_before - qty_pre_fee) * px
        remaining_after = remaining - fee
        if remaining_after <= 0:
            if _get_state(conn, flag_key, "") != "1":
                _set_state(conn, flag_key, "1")
                dbmod.audit(
                    conn, "carry_rebalance_skipped", pos["symbol"], None,
                    f"{STRATEGY} margin_remaining={remaining:.2f} <= 0: "
                    f"price past liquidation level, trim cannot restore",
                    {"strategy": STRATEGY, "version": acct["version"],
                     "position_id": pos["id"], "price": px,
                     "margin_remaining": round(remaining, 4),
                     "ratio_before": round(ratio_before, 4)})
            continue
        qty_after = remaining_after / (REBALANCE_TARGET_RATIO * px)
        notional_before = float(pos["notional"])
        notional_after = qty_after * px
        margin_after = remaining_after
        ratio_after = margin_after / (qty_after * px)
        conn.execute(
            "INSERT INTO paper_carry_rebalances (position_id, ts, price,"
            " qty_before, qty_after, notional_before, notional_after,"
            " margin_before, margin_remaining_before, margin_after,"
            " ratio_before, ratio_after, fee, reason)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pos["id"], now_ms, px, qty_before, qty_after,
             notional_before, notional_after, float(pos["margin"]),
             remaining, margin_after, ratio_before, ratio_after, fee,
             "early_rebalance_ratio_25pct"))
        conn.execute(
            "UPDATE paper_carry_positions SET qty=?, notional=?,"
            " spot_entry_price=?, perp_entry_price=?, margin=?"
            " WHERE id=?",
            (qty_after, notional_after, round(px, 6), round(px, 6),
             margin_after, pos["id"]))
        # Atomic with the ledger row above (audit below commits):
        # equity falls by exactly the trim fee.
        acct["balance"] += notional_before - notional_after - fee
        _save_account(conn, acct, now_ms, commit=False)
        _set_state(conn, flag_key, "")
        dbmod.audit(
            conn, "carry_rebalance", pos["symbol"], None,
            f"{STRATEGY} early rebalance ratio {ratio_before:.1%} -> "
            f"{ratio_after:.1%} qty {qty_before:.6f} -> {qty_after:.6f} "
            f"fee={fee:.4f}",
            {"strategy": STRATEGY, "version": acct["version"],
             "position_id": pos["id"], "price": px,
             "qty_before": qty_before, "qty_after": qty_after,
             "notional_before": round(notional_before, 4),
             "notional_after": round(notional_after, 4),
             "margin_before": float(pos["margin"]),
             "margin_remaining_before": round(remaining, 4),
             "margin_after": round(margin_after, 4),
             "ratio_before": round(ratio_before, 4),
             "ratio_after": round(ratio_after, 4),
             "fee": round(fee, 4)})
        done.append({"symbol": pos["symbol"], "position_id": pos["id"],
                     "price": px, "qty_before": qty_before,
                     "qty_after": qty_after,
                     "ratio_before": round(ratio_before, 4),
                     "ratio_after": round(ratio_after, 4),
                     "fee": round(fee, 4)})
    return done


def liquidation_warnings(conn, acct: dict, now_ms: int) -> list[dict]:
    """Warn (audit, once per breach) when a perp short's unrealised loss
    exceeds 80% of its margin. Never auto-closes: the point is to
    observe the tail in paper. Returns currently-breaching positions."""
    warnings = []
    for pos in open_positions(conn, acct["version"]):
        px = latest_price(conn, pos["symbol"])
        if px is None:
            continue
        perp_loss = pos["qty"] * (px - pos["perp_entry_price"])
        ratio = perp_loss / pos["margin"] if pos["margin"] else 0.0
        flag_key = f"carry_liq_warn_{pos['id']}"
        flagged = _get_state(conn, flag_key, "") == "1"
        if ratio >= LIQUIDATION_WARN_FRACTION:
            warnings.append({"symbol": pos["symbol"],
                             "position_id": pos["id"],
                             "perp_loss": round(perp_loss, 2),
                             "margin": pos["margin"],
                             "loss_ratio": round(ratio, 4)})
            if not flagged:
                _set_state(conn, flag_key, "1")
                dbmod.audit(conn, "liquidation_warning", pos["symbol"], None,
                            f"{STRATEGY} perp_loss={perp_loss:.2f} "
                            f"margin={pos['margin']:.2f} ratio={ratio:.1%}",
                            {"strategy": STRATEGY, "version": acct["version"],
                             "position_id": pos["id"],
                             "perp_loss": round(perp_loss, 4),
                             "margin": pos["margin"],
                             "loss_ratio": round(ratio, 4),
                             "price": px})
        elif flagged:
            _set_state(conn, flag_key, "")
            dbmod.audit(conn, "liquidation_warning_cleared", pos["symbol"],
                        None,
                        f"{STRATEGY} perp_loss={perp_loss:.2f} ratio={ratio:.1%}",
                        {"strategy": STRATEGY, "version": acct["version"],
                         "position_id": pos["id"],
                         "loss_ratio": round(ratio, 4)})
    return warnings


def _halt_checks(conn, rc: dict, acct: dict, eq: float, now_ms: int) -> None:
    """Day rollover + daily-loss / max-DD halt, mirroring runner.run_once
    semantics exactly (daily-loss auto-clears on rollover, DD does not)."""
    today = datetime.fromtimestamp(
        now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    if acct["day_key"] != today:
        acct["day_key"] = today
        acct["day_start_balance"] = eq
        if acct["halted"] and str(acct["halt_reason"] or "").startswith(
                "daily_loss_limit"):
            dbmod.audit(conn, "halt_cleared", None, None,
                        f"{STRATEGY} daily_loss_limit halt auto-cleared "
                        f"on day rollover to {today}",
                        {"strategy": STRATEGY, "version": acct["version"],
                         "previous_halt_reason": acct["halt_reason"],
                         "equity": round(eq, 2)})
            acct["halted"] = 0
            acct["halt_reason"] = None
    acct["peak_balance"] = max(float(acct["peak_balance"]), eq)
    if acct["halted"]:
        return
    day_start = float(acct["day_start_balance"] or eq)
    dd_limit = float(rc.get("strategy_max_drawdown_pct", {}).get(
        STRATEGY, rc["max_drawdown_pct"]))
    if day_start > 0 and (day_start - eq) / day_start >= float(
            rc["daily_loss_limit_pct"]):
        acct["halted"] = 1
        acct["halt_reason"] = (
            f"daily_loss_limit: day_pnl={(eq - day_start):.2f} "
            f"limit={float(rc['daily_loss_limit_pct']):.0%}")
    elif (float(acct["peak_balance"]) > 0
          and (float(acct["peak_balance"]) - eq)
          / float(acct["peak_balance"]) >= dd_limit):
        acct["halted"] = 1
        acct["halt_reason"] = (
            f"max_drawdown: dd={(float(acct['peak_balance']) - eq) / float(acct['peak_balance']):.2%} "
            f"limit={dd_limit:.0%}")
    if acct["halted"]:
        dbmod.audit(conn, "halt", None, None,
                    f"{STRATEGY} {acct['halt_reason']}",
                    {"strategy": STRATEGY, "version": acct["version"],
                     "equity": round(eq, 2)})


def run_carry_cycle(conn, cfg: dict, rc: dict, now_ms: int,
                    block_entries: bool = False, do_collect: bool = True,
                    fetcher=None) -> dict:
    """One F cycle: migrate legacy version -> collect funding ->
    settle -> early rebalance -> warn -> halt checks -> open missing
    positions -> equity snapshot. Called by runner.run_once after the
    A-E loop; returns a summary fragment."""
    version = carry_version(rc)
    migrated = _migrate_legacy_version(conn, version, now_ms)
    acct = _ensure_account(conn, version,
                           float(rc["initial_balance_usdt"]), now_ms)
    rec_diff = reconcile_account(conn, acct, now_ms)

    collect_errors: dict[str, str] = {}
    if do_collect:
        results = collect_funding(conn, cfg, now_ms, fetcher=fetcher)
        collect_errors = {s: e for s, e in results.items() if e}
    n_settled, settled_amount = settle_funding(
        conn, acct, now_ms, skip_symbols=set(collect_errors))
    rebalances = rebalance_early(conn, acct, now_ms)
    warnings = liquidation_warnings(conn, acct, now_ms)

    _halt_checks(conn, rc, acct, equity(conn, acct), now_ms)
    entries = 0
    if not block_entries and not acct["halted"]:
        entries = _open_missing_positions(conn, cfg, acct, now_ms)

    eq = equity(conn, acct)
    conn.execute(
        "INSERT INTO paper_equity (ts, strategy, version, equity)"
        " VALUES (?,?,?,?)", (now_ms, STRATEGY, version, round(eq, 4)))
    conn.commit()
    _save_account(conn, acct, now_ms)

    funding_total = conn.execute(
        "SELECT COALESCE(SUM(s.amount), 0) FROM paper_funding_settlements s"
        " JOIN paper_carry_positions p ON p.id = s.position_id"
        " WHERE p.strategy=? AND p.version=?",
        (STRATEGY, version)).fetchone()[0]
    fees_total = conn.execute(
        "SELECT COALESCE(SUM(entry_fee + COALESCE(exit_fee, 0)), 0)"
        " FROM paper_carry_positions WHERE strategy=? AND version=?",
        (STRATEGY, version)).fetchone()[0]
    fees_total += conn.execute(
        "SELECT COALESCE(SUM(r.fee), 0) FROM paper_carry_rebalances r"
        " JOIN paper_carry_positions p ON p.id = r.position_id"
        " WHERE p.strategy=? AND p.version=?",
        (STRATEGY, version)).fetchone()[0]
    return {
        "version": version,
        "balance": round(float(acct["balance"]), 2),
        "reconcile_diff": round(rec_diff, 4),
        "equity": round(eq, 2),
        "halted": bool(acct["halted"]),
        "halt_reason": acct["halt_reason"],
        "open_positions": len(open_positions(conn, version)),
        "entries": entries,
        "settlements": n_settled,
        "settlement_amount": settled_amount,
        "migrated_from": LEGACY_VERSION if migrated else None,
        "rebalances": rebalances,
        "rebalance_fee": round(sum(r["fee"] for r in rebalances), 4),
        "funding_total": round(float(funding_total), 4),
        "fees_total": round(float(fees_total), 4),
        "liquidation_warnings": warnings,
        "collect_errors": collect_errors,
    }
