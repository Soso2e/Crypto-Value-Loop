"""Live paper runner (STEP 3). Paper-only: no order code exists here.

One cycle (`run_once`):
  collect latest candles -> for each strategy (independent paper account,
  independent positions) evaluate exits, then entries through the risk
  gate -> record EVERY decision in audit_log -> snapshot equity.

The strategies wired in here LOST money on the untouched STEP 2 test data.
This runner is therefore explicitly an *evidence-collection* harness, not
a profit machine: it gathers forward, out-of-sample paper evidence under
realistic costs so the research loop can judge the strategies on data
nobody tuned on. Nothing here presumes profitability.

Safety devices (all fail-closed for NEW entries; exits always run):
  * kill switch: if the kill-switch file exists, no new entries.
  * per-strategy daily loss limit and max-drawdown halt (persisted in
    paper_accounts.halted). A daily-loss halt auto-clears when the UTC
    day rolls over (the limit is defined per day, so carrying it into
    the next day only freezes evidence collection; the halt check then
    re-evaluates against the new day). A max-drawdown halt does NOT
    auto-clear: a deep drawdown is a judgement call, so a human clears
    it by editing the DB / config.
  * anomaly stop: consecutive total collect failures, or every series
    stale, blocks entries and is written to the audit log.

Idempotency: paper_positions has UNIQUE(strategy, version, symbol,
interval, entry_candle_time) — re-running a cycle on the same candle can
never open a second position for that candle, even after the first one
was closed inside the same candle window.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import carry, collector, db as dbmod, risk
from .models import SignalCandidate
from .strategies import ALL_STRATEGIES, DailyTrendMomentum, MultiHorizonTrend

INTERVAL_MS = {"15m": 15 * 60 * 1000, "1h": 60 * 60 * 1000,
               "1d": 24 * 60 * 60 * 1000}

# Live roster. A/B/C are the STEP 2 strategies (ALL_STRATEGIES, also the
# backtest defaults); D_daily_trend joined in research cycle #4 and
# E_multi_horizon_trend in cycle #6, each after passing pre-registered
# daily-bar validation (docs/research_cycle.md). Each strategy declares
# its own intervals (A/B/C: 15m/1h, D/E: 1d); the runner collects and
# freshness-checks the union. C remains in the roster while manually
# halted so its open positions still exit. F_funding_carry joined in
# cycle #11 (user-approved 2026-12-15): it does not fit the
# signal/exit interface (always-on two-leg positions + funding
# settlements), so it runs as a separate carry cycle in run_once via
# cvl/carry.py, under the same kill-switch/anomaly/halt discipline.
RUNNER_STRATEGIES = ALL_STRATEGIES + [DailyTrendMomentum(),
                                      MultiHorizonTrend()]


def runner_intervals(cfg: dict) -> list[str]:
    out = list(cfg.get("intervals", []))
    for strategy in RUNNER_STRATEGIES:
        for interval in getattr(strategy, "intervals", ()):
            if interval not in out:
                out.append(interval)
    return out


def _runner_cfg(cfg: dict) -> dict:
    rc = dict(cfg.get("runner", {}))
    rc.setdefault("initial_balance_usdt",
                  float(cfg.get("paper", {}).get("initial_balance_usdt", 10000.0)))
    rc.setdefault("gate_version", "v2")
    rc.setdefault("daily_loss_limit_pct", 0.03)
    rc.setdefault("max_drawdown_pct", 0.10)
    rc.setdefault("killswitch_file", "KILLSWITCH")
    rc.setdefault("max_consecutive_collect_failures", 3)
    rc.setdefault("stale_multiplier", 4)  # stale if age > 4 x interval length
    rc.setdefault("strategy_versions", {})  # per-strategy label overrides
    rc.setdefault("strategy_params", {})    # per-strategy param overrides
    rc.setdefault("strategy_max_drawdown_pct", {})  # per-strategy DD halt overrides
    rc.setdefault("strategy_max_concurrent", {})  # per-strategy concurrent cap
    rc.setdefault("strategy_same_symbol_dedup", {})  # per-strategy dedup flags
    rc.setdefault("strategy_batch_cap", {})  # per-strategy same-cycle entry cap
    return rc


def strategy_max_concurrent(rc: dict, strategy_name: str) -> int | None:
    """Concurrent open-position cap for a strategy, or None (uncapped).

    Cycle #21 (2026-12-23): A capped at 3 after passing all four
    pre-registered criteria (test net -2,515.17 -> -1,552.39,
    expectancy -9.49 -> -8.04, trades 193/265, train expectancy
    -6.00 -> -5.34). Other strategies stay uncapped unless configured.
    """
    caps = rc.get("strategy_max_concurrent") or {}
    if strategy_name not in caps:
        return None
    return int(caps[strategy_name])


def strategy_same_symbol_dedup(rc: dict, strategy_name: str) -> bool:
    """One open position per symbol (any interval) for a strategy.

    Cycle #25 (2026-12-27): B adopted after the calendar-aligned
    re-test of cycle #24's dedup passed all five pre-registered
    criteria (train -6,023.87 -> -4,186.16, expectancy -9.79 ->
    -9.47; test -4,219.17 -> -2,720.10, expectancy -8.26 -> -6.46,
    trades 421/511). Other strategies stay off unless configured.
    """
    flags = rc.get("strategy_same_symbol_dedup") or {}
    return bool(flags.get(strategy_name, False))


def strategy_batch_cap(rc: dict, strategy_name: str) -> int | None:
    """Max new entries per runner cycle for a strategy, or None.

    Cycle #29 (2027-01-02): B capped at 2 after passing all five
    pre-registered criteria (train net -3,951.04 -> -2,934.00,
    expectancy -8.41 -> -7.52; test net -3,554.80 -> -2,609.18,
    expectancy -8.15 -> -7.41, trades 352/436). Same-timestamp
    multi-symbol signals are a correlated market-wide dip, not
    independent readings. Other strategies stay uncapped unless
    configured.
    """
    caps = rc.get("strategy_batch_cap") or {}
    if strategy_name not in caps:
        return None
    return int(caps[strategy_name])


def _batch_rejected_before(conn, strategy_name: str, version: str,
                           symbol: str, interval: str,
                           candle_open_time: int) -> bool:
    """True if this exact signal candle was already batch-cap
    rejected, so it is not re-entered off the same closed bar on a
    later 15m cycle (backtest batches are one-shot by entry_time)."""
    rows = conn.execute(
        "SELECT context_json FROM audit_log WHERE event_type='rejected'"
        " AND symbol=? AND interval=? AND reason LIKE ?",
        (symbol, interval, f"{strategy_name} batch_cap%")).fetchall()
    for row in rows:
        try:
            ctx = json.loads(row[0] or "{}")
        except (TypeError, ValueError):
            continue
        if (ctx.get("version") == version
                and ctx.get("candle_open_time") == candle_open_time):
            return True
    return False


def strategy_version(rc: dict, strategy_name: str | None = None) -> str:
    """Live results are labelled with the gate version so they can never
    be confused with the STEP 2 v1 backtest results. A strategy whose
    parameters changed in a research cycle gets its own label via
    runner.strategy_versions (e.g. A -> live-v3 in cycle #2) so its new
    record never mixes with the old one, while unchanged strategies keep
    their existing account and history."""
    overrides = rc.get("strategy_versions") or {}
    if strategy_name is not None and strategy_name in overrides:
        return str(overrides[strategy_name])
    return f"live-{rc.get('gate_version', 'v2')}"


def strategy_params(rc: dict, strategy) -> dict:
    """Live parameters: strategy defaults plus any research-cycle
    overrides from runner.strategy_params."""
    params = dict(strategy.default_params)
    params.update((rc.get("strategy_params") or {}).get(strategy.name, {}))
    return params


def killswitch_active(cfg: dict) -> bool:
    rc = _runner_cfg(cfg)
    p = Path(cfg["_project_root"]) / str(rc["killswitch_file"])
    return p.exists()


def _get_state(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM runner_state WHERE key=?",
                       (key,)).fetchone()
    return row[0] if row else default


def _set_state(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO runner_state (key, value) VALUES (?,?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    conn.commit()


def ensure_account(conn, strategy_name: str, version: str,
                   initial_balance: float, now_ms: int) -> dict:
    row = conn.execute(
        "SELECT * FROM paper_accounts WHERE strategy=? AND version=?",
        (strategy_name, version)).fetchone()
    if row is None:
        today = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        conn.execute(
            "INSERT INTO paper_accounts (strategy, version, balance,"
            " initial_balance, peak_balance, day_key, day_start_balance,"
            " halted, halt_reason, updated_at) VALUES (?,?,?,?,?,?,?,0,NULL,?)",
            (strategy_name, version, initial_balance, initial_balance,
             initial_balance, today, initial_balance, now_ms))
        conn.commit()
        row = conn.execute(
            "SELECT * FROM paper_accounts WHERE strategy=? AND version=?",
            (strategy_name, version)).fetchone()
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


def expected_balance(conn, acct: dict) -> float:
    """The balance implied by the position ledger alone:

        initial + SUM(net_pnl of closed) - SUM(notional + fee_in of open)

    Entry/exit accounting below is written so this identity holds exactly
    (balance moves use the same rounded values that are stored in
    paper_positions), which makes the ledger a self-checking source of
    truth for the cash balance.
    """
    closed = conn.execute(
        "SELECT COALESCE(SUM(net_pnl), 0) FROM paper_positions"
        " WHERE strategy=? AND version=? AND status='closed'",
        (acct["strategy"], acct["version"])).fetchone()[0]
    open_cost = conn.execute(
        "SELECT COALESCE(SUM(notional + fee_in), 0) FROM paper_positions"
        " WHERE strategy=? AND version=? AND status='open'",
        (acct["strategy"], acct["version"])).fetchone()[0]
    return float(acct["initial_balance"]) + float(closed) - float(open_cost)


def reconcile_account(conn, acct: dict, now_ms: int,
                      epsilon: float = 0.01) -> float:
    """Correct paper_accounts.balance from the position ledger.

    Defence-in-depth for the 2026-12-08 incident: a cycle was killed by a
    VM replacement after an exit's position row was committed but before
    the balance was saved, leaving strategy B short by exactly the two
    exits' proceeds (2,677.58 USDT) and tripping a bogus daily-loss halt
    the next day. Fills are now committed atomically with the balance
    (see _check_exits / _check_entries), and this reconcile — run at the
    start of every cycle — repairs any residual drift the same way the
    manual correction did: expected = initial + SUM(net_pnl) - open cost.
    Returns the signed correction applied (0.0 when within epsilon).
    """
    expected = expected_balance(conn, acct)
    diff = expected - float(acct["balance"])
    if abs(diff) <= epsilon:
        return 0.0
    old = float(acct["balance"])
    acct["balance"] = expected
    _save_account(conn, acct, now_ms, commit=False)
    # dbmod.audit() commits, so the account update and its audit record
    # land in the same transaction.
    dbmod.audit(conn, "reconcile_correction", None, None,
                f"{acct['strategy']} balance {old:.2f} -> {expected:.2f} "
                f"(diff {diff:+.2f})",
                {"strategy": acct["strategy"], "version": acct["version"],
                 "old_balance": round(old, 4),
                 "expected_balance": round(expected, 4),
                 "diff": round(diff, 4)})
    return diff


def _open_positions(conn, strategy_name: str, version: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM paper_positions WHERE strategy=? AND version=?"
        " AND status='open' ORDER BY id", (strategy_name, version))]


def _latest_close(conn, symbol: str, interval: str) -> float | None:
    row = conn.execute(
        "SELECT close FROM candles WHERE symbol=? AND interval=?"
        " ORDER BY open_time DESC LIMIT 1", (symbol, interval)).fetchone()
    return float(row[0]) if row else None


def _equity(conn, acct: dict) -> float:
    eq = float(acct["balance"])
    for pos in _open_positions(conn, acct["strategy"], acct["version"]):
        px = _latest_close(conn, pos["symbol"], pos["interval"])
        if px is not None:
            eq += pos["qty"] * px
    return eq


def _check_exits(conn, cfg: dict, rc: dict, strategy, acct: dict,
                 now_ms: int) -> int:
    """Evaluate exit conditions for this strategy's open positions.
    Returns the number of positions closed. Exits run even when halted /
    kill-switched: safety devices stop risk-taking, not risk-reduction."""
    cfg_bt = cfg.get("backtest", {})
    fee_rate = float(cfg_bt.get("fee_rate", 0.001))
    min_slip = float(cfg_bt.get("min_slippage_pct", 0.0005))
    max_hold_map = cfg_bt.get("max_hold_bars", {})
    params = strategy_params(rc, strategy)
    exit_cfg = strategy.exit_cfg
    closed = 0
    for pos in _open_positions(conn, acct["strategy"], acct["version"]):
        candles = dbmod.load_candles(conn, pos["symbol"], pos["interval"],
                                     limit=10 ** 9)
        candles = [c for c in candles if c.close_time <= now_ms]
        if not candles:
            continue
        idxs = [i for i, c in enumerate(candles)
                if c.open_time == pos["entry_candle_time"]]
        if not idxs:
            continue
        entry_idx = idxs[0]
        i = len(candles) - 1
        bar = candles[i]
        reason, raw_price = None, bar.close
        sl = pos["entry_price"] * (1.0 - float(exit_cfg["stop_loss_pct"]))
        tp = pos["entry_price"] * (1.0 + float(exit_cfg["take_profit_pct"]))
        if bar.low <= sl:
            reason, raw_price = "stop_loss", sl
        elif bar.high >= tp:
            reason, raw_price = "take_profit", tp
        elif i - entry_idx >= int(max_hold_map.get(pos["interval"], 48)):
            reason = "time_exit"
        elif (exit_cfg.get("volume_drop_exit")
              and bar.volume <= float(exit_cfg["volume_drop_ratio"]) * pos["entry_volume"]):
            reason = "volume_drop_exit"
        elif strategy.signal_exit(candles, i, params, entry_idx):
            reason = "signal_exit"
        if reason is None:
            continue
        slip = max(min_slip, risk.estimate_slippage_pct(candles[-24:], pos["notional"]))
        fill = raw_price * (1.0 - slip)
        proceeds = pos["qty"] * fill
        fee_out = proceeds * fee_rate
        net_pnl = (proceeds - fee_out) - (pos["notional"] + pos["fee_in"])
        # Credit the balance with the *stored* (rounded) ledger values so
        # expected_balance() reproduces the balance exactly.
        acct["balance"] += round(net_pnl, 4) + pos["notional"] + pos["fee_in"]
        conn.execute(
            "UPDATE paper_positions SET status='closed', exit_time=?,"
            " exit_price=?, exit_reason=?, net_pnl=? WHERE id=?",
            (now_ms, round(fill, 6), reason, round(net_pnl, 4), pos["id"]))
        # Atomic fill: the position close and the new cash balance are
        # written in ONE transaction (dbmod.audit below performs the
        # commit). Before this fix the position was committed first and
        # the balance only saved at end-of-cycle, so a kill in between
        # silently lost the proceeds (2026-12-08, strategy B, 2,677.58).
        _save_account(conn, acct, now_ms, commit=False)
        dbmod.audit(conn, "paper_exit", pos["symbol"], pos["interval"],
                    f"{strategy.name} {reason} pnl={net_pnl:.2f}",
                    {"strategy": strategy.name, "version": acct["version"],
                     "position_id": pos["id"], "exit_reason": reason,
                     "exit_price": round(fill, 6), "net_pnl": round(net_pnl, 4)})
        closed += 1
    return closed


def _check_entries(conn, cfg: dict, rc: dict, strategy, acct: dict,
                   now_ms: int, summary: dict) -> None:
    cfg_risk = cfg.get("risk", {})
    cfg_bt = cfg.get("backtest", {})
    fee_rate = float(cfg_bt.get("fee_rate", 0.001))
    min_slip = float(cfg_bt.get("min_slippage_pct", 0.0005))
    gate_version = str(rc["gate_version"])
    params = strategy_params(rc, strategy)
    entered_this_cycle = 0
    for symbol in cfg["symbols"]:
        for interval in getattr(strategy, "intervals", cfg["intervals"]):
            candles = dbmod.load_candles(conn, symbol, interval, limit=500)
            candles = [c for c in candles if c.close_time <= now_ms]
            if len(candles) < 60:
                dbmod.audit(conn, "skipped", symbol, interval,
                            f"{strategy.name} insufficient_data n={len(candles)}",
                            {"strategy": strategy.name, "version": acct["version"]})
                summary["skipped"] += 1
                continue
            open_here = [p for p in _open_positions(conn, acct["strategy"], acct["version"])
                         if p["symbol"] == symbol and p["interval"] == interval]
            if open_here:
                summary["skipped"] += 1
                continue  # one position per (strategy, symbol, interval)
            i = len(candles) - 1
            bar = candles[i]
            if not strategy.entry_signal(candles, i, params):
                dbmod.audit(conn, "skipped", symbol, interval,
                            f"{strategy.name} no_signal",
                            {"strategy": strategy.name, "version": acct["version"],
                             "candle_open_time": bar.open_time})
                summary["skipped"] += 1
                continue
            if (strategy_batch_cap(rc, strategy.name) is not None
                    and _batch_rejected_before(
                        conn, strategy.name, acct["version"], symbol,
                        interval, bar.open_time)):
                summary["skipped"] += 1
                dbmod.audit(
                    conn, "skipped", symbol, interval,
                    f"{strategy.name} batch_cap_same_candle_skip",
                    {"strategy": strategy.name,
                     "version": acct["version"],
                     "candle_open_time": bar.open_time})
                continue
            summary["candidates"] += 1
            cand = SignalCandidate(
                symbol=symbol, interval=interval, detected_at=bar.close_time,
                price=bar.close, signals=[strategy.name],
                signal_context={"strategy": strategy.name, "params": params,
                                "candle_open_time": bar.open_time,
                                "close": bar.close, "volume": bar.volume})
            dbmod.audit(conn, "candidate", symbol, interval,
                        f"{strategy.name} entry_signal",
                        {"strategy": strategy.name, "version": acct["version"],
                         "candidate": cand.to_dict()})
            decision = risk.evaluate(cand, candles, float(acct["balance"]),
                                     cfg_risk, gate_version=gate_version)
            if not decision.approved:
                summary["rejected"] += 1
                dbmod.audit(conn, "rejected", symbol, interval,
                            f"{strategy.name} " + "; ".join(decision.reasons),
                            {"strategy": strategy.name, "version": acct["version"],
                             "decision": decision.to_dict()})
                continue
            # Concurrent-position cap (cycle #21, A=3): checked after
            # the risk gate, mirroring the backtest overlay which
            # filters gate-approved trades in entry order. Entries
            # made earlier in this same cycle are already in the DB,
            # so the count includes them.
            cap = strategy_max_concurrent(rc, strategy.name)
            if cap is not None:
                open_count = len(_open_positions(
                    conn, acct["strategy"], acct["version"]))
                if open_count >= cap:
                    summary["rejected"] += 1
                    dbmod.audit(
                        conn, "rejected", symbol, interval,
                        f"{strategy.name} concurrent_cap: "
                        f"open={open_count} >= cap={cap}",
                        {"strategy": strategy.name,
                         "version": acct["version"],
                         "open_positions": open_count, "cap": cap})
                    continue
            # Same-symbol dedup (cycle #25, B): checked after the risk
            # gate, mirroring the backtest overlay. The same
            # (symbol, interval) case is already skipped above; this
            # catches the same symbol held on another interval.
            if strategy_same_symbol_dedup(rc, strategy.name):
                dup = [p for p in _open_positions(
                    conn, acct["strategy"], acct["version"])
                    if p["symbol"] == symbol]
                if dup:
                    summary["rejected"] += 1
                    dbmod.audit(
                        conn, "rejected", symbol, interval,
                        f"{strategy.name} same_symbol_dedup: "
                        f"open {symbol} {dup[0]['interval']}",
                        {"strategy": strategy.name,
                         "version": acct["version"],
                         "open_interval": dup[0]["interval"]})
                    continue
            # Simultaneous-batch cap (cycle #29, B=2): checked after
            # the risk gate and dedup, mirroring the backtest overlay
            # (dedup first, then at most 2 entries per entry_time).
            batch_cap = strategy_batch_cap(rc, strategy.name)
            if batch_cap is not None and entered_this_cycle >= batch_cap:
                summary["rejected"] += 1
                dbmod.audit(
                    conn, "rejected", symbol, interval,
                    f"{strategy.name} batch_cap: "
                    f"entered={entered_this_cycle} >= cap={batch_cap}",
                    {"strategy": strategy.name,
                     "version": acct["version"],
                     "candle_open_time": bar.open_time,
                     "entered_this_cycle": entered_this_cycle,
                     "cap": batch_cap})
                continue
            notional = decision.position_notional_usdt
            slip = max(min_slip, decision.estimated_slippage_pct)
            # Optional strategy sizing hook (cycle #4, D vol targeting):
            # gate decides approval, strategy sets fraction of balance;
            # slippage re-estimated at actual size, cap re-checked.
            sizing = getattr(strategy, "sizing_fraction", None)
            taper_applied = False
            if sizing is not None:
                frac = float(sizing(candles, i, params))
                notional = round(min(float(acct["balance"]) * frac,
                                     float(acct["balance"])), 2)
                # Optional drawdown taper (research cycle #9, default
                # off via dd_taper_threshold=0): while account equity
                # is at least the threshold below its running peak,
                # new entries are sized at dd_taper_factor. Mirrors
                # cvl.cycle5.run_portfolio exactly (peak_balance is the
                # equity peak, updated before entries each cycle).
                taper_threshold = float(
                    params.get("dd_taper_threshold", 0.0) or 0.0)
                if taper_threshold > 0:
                    equity_now = _equity(conn, acct)
                    peak_now = max(float(acct["peak_balance"]), equity_now)
                    if (peak_now > 0
                            and (peak_now - equity_now) / peak_now
                            >= taper_threshold):
                        notional = round(
                            notional * float(
                                params.get("dd_taper_factor", 0.5)), 2)
                        taper_applied = True
                slip = max(min_slip, risk.estimate_slippage_pct(
                    candles, notional))
                if notional <= 0 or slip > float(
                        cfg_risk.get("max_slippage_pct", 0.019)):
                    summary["rejected"] += 1
                    dbmod.audit(conn, "rejected", symbol, interval,
                                f"{strategy.name} sizing_hook_reject "
                                f"frac={frac:.4f} slip={slip:.4f}",
                                {"strategy": strategy.name,
                                 "version": acct["version"]})
                    continue
            fill = bar.close * (1.0 + slip)
            qty = notional / fill if fill else 0.0
            fee_in = notional * fee_rate
            if qty <= 0 or notional + fee_in > float(acct["balance"]):
                summary["rejected"] += 1
                dbmod.audit(conn, "rejected", symbol, interval,
                            f"{strategy.name} insufficient_balance_for_fees",
                            {"strategy": strategy.name, "version": acct["version"]})
                continue
            try:
                cur = conn.execute(
                    "INSERT INTO paper_positions (strategy, version, symbol,"
                    " interval, status, entry_candle_time, entry_time,"
                    " entry_price, qty, notional, fee_in, entry_volume)"
                    " VALUES (?,?,?,?,'open',?,?,?,?,?,?,?)",
                    (strategy.name, acct["version"], symbol, interval,
                     bar.open_time, now_ms, round(fill, 6), qty,
                     round(notional, 2), round(fee_in, 4), bar.volume))
                # Atomic fill (same reasoning as exits): deduct the cash
                # with the stored rounded values and persist the account
                # in the SAME transaction; dbmod.audit below commits.
                acct["balance"] -= round(notional, 2) + round(fee_in, 4)
                _save_account(conn, acct, now_ms, commit=False)
            except Exception:
                # UNIQUE(strategy, version, symbol, interval,
                # entry_candle_time) hit: this candle was already traded.
                conn.rollback()
                summary["skipped"] += 1
                dbmod.audit(conn, "skipped", symbol, interval,
                            f"{strategy.name} duplicate_candle_idempotent_skip",
                            {"strategy": strategy.name, "version": acct["version"],
                             "candle_open_time": bar.open_time})
                continue
            summary["entries"] += 1
            entered_this_cycle += 1
            dbmod.audit(conn, "paper_entry", symbol, interval,
                        f"{strategy.name} notional={notional:.2f} fill={fill:.4f}",
                        {"strategy": strategy.name, "version": acct["version"],
                         "position_id": int(cur.lastrowid), "notional": notional,
                         "fill_price": round(fill, 6),
                         "dd_taper_applied": taper_applied,
                         "decision": decision.to_dict()})


def run_once(conn, cfg: dict, do_collect: bool = True,
             now_ms: int | None = None) -> dict:
    """Run one full paper cycle. Returns a summary dict (also audited)."""
    rc = _runner_cfg(cfg)
    version = strategy_version(rc)
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    summary = {"ts": now_ms, "version": version, "entries": 0, "exits": 0,
               "candidates": 0, "rejected": 0, "skipped": 0,
               "collect_errors": 0, "collect_new_rows": 0,
               "collect_skipped_fresh": 0,
               "killswitch": killswitch_active(cfg), "anomaly": None,
               "halted": [], "strategies": {}}

    intervals = runner_intervals(cfg)
    # --- observe: refresh market data -------------------------------------
    if do_collect:
        res = collector.collect_all(conn, cfg, intervals=intervals,
                                    now_ms=now_ms)
        summary["collect_errors"] = len(res["errors"])
        summary["collect_new_rows"] = res["new_rows"]
        summary["collect_skipped_fresh"] = res.get("skipped_fresh", 0)
        total_series = len(cfg["symbols"]) * len(intervals)
        if total_series and len(res["errors"]) >= total_series:
            fails = int(_get_state(conn, "consecutive_collect_failures", "0") or 0) + 1
        else:
            fails = 0
        _set_state(conn, "consecutive_collect_failures", str(fails))
        if fails >= int(rc["max_consecutive_collect_failures"]):
            summary["anomaly"] = f"collect_failed_{fails}_consecutive_cycles"
    else:
        fails = int(_get_state(conn, "consecutive_collect_failures", "0") or 0)

    # --- freshness check ----------------------------------------------------
    stale_series = []
    for symbol in cfg["symbols"]:
        for interval in intervals:
            row = conn.execute(
                "SELECT MAX(close_time) FROM candles WHERE symbol=? AND interval=?",
                (symbol, interval)).fetchone()
            latest = row[0] if row else None
            limit_ms = INTERVAL_MS.get(interval, 3600000) * int(rc["stale_multiplier"])
            if latest is None or now_ms - int(latest) > limit_ms:
                stale_series.append(f"{symbol}/{interval}")
    summary["stale_series"] = stale_series
    if len(stale_series) == len(cfg["symbols"]) * len(intervals):
        summary["anomaly"] = "all_series_stale"
    if summary["anomaly"]:
        dbmod.audit(conn, "anomaly", None, None, summary["anomaly"],
                    {"stale_series": stale_series,
                     "consecutive_collect_failures": fails})

    block_entries = bool(summary["killswitch"] or summary["anomaly"])
    if summary["killswitch"]:
        dbmod.audit(conn, "killswitch", None, None,
                    "killswitch_file_present_new_entries_blocked", {})

    # --- per-strategy independent accounts ----------------------------------
    summary["versions"] = {}
    for strategy in RUNNER_STRATEGIES:
        version = strategy_version(rc, strategy.name)
        summary["versions"][strategy.name] = version
        acct = ensure_account(conn, strategy.name, version,
                              float(rc["initial_balance_usdt"]), now_ms)
        # repair any cash/ledger drift left by a killed cycle BEFORE the
        # balance feeds halt checks or position sizing (see
        # reconcile_account; this is what the manual B correction did).
        rec_diff = reconcile_account(conn, acct, now_ms)
        # exits first (risk reduction is never blocked)
        summary["exits"] += _check_exits(conn, cfg, rc, strategy, acct, now_ms)
        # day rollover + halt checks on mark-to-market equity
        equity = _equity(conn, acct)
        today = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        if acct["day_key"] != today:
            acct["day_key"] = today
            acct["day_start_balance"] = equity
            # Daily-loss halts are defined per UTC day, so they expire
            # with the day (research cycle #2 design fix). Max-drawdown
            # halts deliberately do NOT auto-clear (human judgement).
            # The halt checks below then re-evaluate: a still-breached
            # drawdown re-halts in this same cycle.
            if acct["halted"] and str(acct["halt_reason"] or "").startswith(
                    "daily_loss_limit"):
                dbmod.audit(conn, "halt_cleared", None, None,
                            f"{strategy.name} daily_loss_limit halt "
                            f"auto-cleared on day rollover to {today}",
                            {"strategy": strategy.name, "version": version,
                             "previous_halt_reason": acct["halt_reason"],
                             "equity": round(equity, 2)})
                acct["halted"] = 0
                acct["halt_reason"] = None
        acct["peak_balance"] = max(float(acct["peak_balance"]), equity)
        if not acct["halted"]:
            day_start = float(acct["day_start_balance"] or equity)
            if day_start > 0 and (day_start - equity) / day_start >= float(rc["daily_loss_limit_pct"]):
                acct["halted"] = 1
                acct["halt_reason"] = (
                    f"daily_loss_limit: day_pnl={(equity - day_start):.2f} "
                    f"limit={float(rc['daily_loss_limit_pct']):.0%}")
            elif (float(acct["peak_balance"]) > 0
                  and (float(acct["peak_balance"]) - equity) / float(acct["peak_balance"])
                  >= float(rc.get("strategy_max_drawdown_pct", {}).get(
                      strategy.name, rc["max_drawdown_pct"]))):
                dd_limit = float(rc.get("strategy_max_drawdown_pct", {}).get(
                    strategy.name, rc["max_drawdown_pct"]))
                acct["halted"] = 1
                acct["halt_reason"] = (
                    f"max_drawdown: dd={(float(acct['peak_balance']) - equity) / float(acct['peak_balance']):.2%} "
                    f"limit={dd_limit:.0%}")
            if acct["halted"]:
                dbmod.audit(conn, "halt", None, None,
                            f"{strategy.name} {acct['halt_reason']}",
                            {"strategy": strategy.name, "version": version,
                             "equity": round(equity, 2)})
        if acct["halted"]:
            summary["halted"].append(strategy.name)
        # entries
        if not block_entries and not acct["halted"]:
            _check_entries(conn, cfg, rc, strategy, acct, now_ms, summary)
        equity = _equity(conn, acct)
        conn.execute(
            "INSERT INTO paper_equity (ts, strategy, version, equity)"
            " VALUES (?,?,?,?)", (now_ms, strategy.name, version, round(equity, 4)))
        conn.commit()
        _save_account(conn, acct, now_ms)
        summary["strategies"][strategy.name] = {
            "version": version,
            "balance": round(float(acct["balance"]), 2),
            "reconcile_diff": round(rec_diff, 4),
            "equity": round(equity, 2), "halted": bool(acct["halted"]),
            "halt_reason": acct["halt_reason"],
            "open_positions": len(_open_positions(conn, strategy.name, version))}

    # --- F_funding_carry (cycle #11): separate two-leg accounting -------
    carry_summary = carry.run_carry_cycle(
        conn, cfg, rc, now_ms, block_entries=block_entries,
        do_collect=do_collect)
    summary["versions"][carry.STRATEGY] = carry_summary["version"]
    summary["strategies"][carry.STRATEGY] = {
        "version": carry_summary["version"],
        "balance": carry_summary["balance"],
        "reconcile_diff": carry_summary["reconcile_diff"],
        "equity": carry_summary["equity"],
        "halted": carry_summary["halted"],
        "halt_reason": carry_summary["halt_reason"],
        "open_positions": carry_summary["open_positions"]}
    summary["carry"] = carry_summary
    summary["entries"] += carry_summary["entries"]
    if carry_summary["halted"]:
        summary["halted"].append(carry.STRATEGY)

    cycles = int(_get_state(conn, "cycles_total", "0") or 0) + 1
    _set_state(conn, "cycles_total", str(cycles))
    _set_state(conn, "last_cycle_ts", str(now_ms))
    _set_state(conn, "last_cycle_summary", json.dumps(summary, ensure_ascii=False))
    summary["cycles_total"] = cycles
    dbmod.audit(conn, "runner_cycle", None, None,
                f"cycle={cycles} entries={summary['entries']} exits={summary['exits']} "
                f"candidates={summary['candidates']} rejected={summary['rejected']} "
                f"skipped={summary['skipped']}", summary)
    return summary
