"""Research cycle #26 (2026-12-28): B post-stop-loss same-symbol
cooldown + B cap3-on-top-of-dedup diagnostic.

Live observation (DB, 2026-12-28 ~13:01 UTC, trailing 24h, cycle
1636, cvl-runner active): A live-v4 0 entries / 0 exits, equity
9,958.58 (cum 17, 7 wins, -41.42). B live-v3 (first day after the
cycle #25 dedup adoption) 7 entries / 5 exits (2 wins, -114.44;
stop_loss 2 trades -102.25, signal_exit 3 trades -12.19), 2 open
(ETH 1h, XRP 15m), equity 9,856.88 (cum 5 closed, 2 wins,
-114.44). Both stop_losses (BTC 15m -62.09, XRP 15m -40.16) exited
at 07:42:53 UTC and B re-entered the SAME symbols in the same
cycle (BTC closed +7.40 later; XRP still open). Dedup fired 22
times in the audit log. D live-d1 / E live-e2 flat 10,000, 0
trades. F live-f2 18 settlements +0.2843, cum 252 settlements
funding +12.7953 vs fees 10.0002, equity 10,002.80, 0 rebalances,
no liquidation warning. Halt: C manual stop only; reconcile_diff
0.0 all. Audit 24h: candidates 97 (A2/B95) / entries 7 / exits 5 /
rejections 90 (low_liquidity 68, same_symbol_dedup 22) /
no_signal skips 2,311 / collect_error 7 (Binance -1003 shared-IP
ban) / funding_collect_error 6 / runner cycles 72. Total equity
(A/B/D/E/F) 49,818.26 vs 49,961.09 after yesterday's B account
replacement (not an operating loss baseline; B live-v3 day-1
equity change is -143.12 including unrealised).

Two hypotheses, fixed BEFORE running (trial ledger 33 -> 35).
Common method: same calendar-aligned window/split as cycle #25
(common window from the latest series start, split at calendar
midpoint, trades assigned by entry_time), B live defaults, gate
v2, fee 0.1%/side + slippage proxy, next-bar-open fills. The
BASELINE is the current live configuration: the raw stream with
the same-symbol dedup overlay (cycle #24 apply_filters) applied.
Variants are simultaneous chronological overlays on the raw
stream, mirroring a runner that checks all filters after the
risk gate. Per-trade PnL unchanged (first-order overlay, as in
#12/#21/#23/#24/#25); replacement signals a live runner might
take instead are not modelled.

H1 (B post-stop-loss cooldown, adoption-eligible): after an
accepted same-symbol trade exits via stop_loss, reject new
entries in that symbol for 4 hours (one variant only; 4h is the
1h strategy's RSI window scale and half a funding period, fixed
here, no other duration tried). Rationale: a stop_loss means the
dip kept falling through -3%; immediate re-entry buys the same
falling move again (observed twice today). Adoption criteria
(ALL required, same 5 as #24/#25, vs the dedup baseline):
  1. test net PnL improves
  2. test expectancy per trade improves
  3. test trades >= 50% of baseline
  4. train expectancy per trade improves
  5. train net PnL improves
Pass -> implement runner.strategy_stop_cooldown_hours for B only
and restart B under live-v4 / fresh 10,000 (live-v3 record kept
separate). Fail -> live unchanged. No other cooldown variant
(other durations, any-exit cooldown, cross-symbol) is tried.

H2 (B concurrent cap 3 on top of dedup, DIAGNOSTIC ONLY): cycle
#12 rejected cap=3 alone (train expectancy worsened) before
dedup existed; today B peaked at 4 concurrent despite dedup.
Variant = dedup + cap3 simultaneous. Same 5 criteria are
reported, but the result does NOT license a live change today
(cap was already rejected once; a pass here would need its own
pre-registered adoption cycle, a fail closes the interaction
question). This avoids adopting two interacting filters from
one day's observation.

Caveats: common window is short (~86 days from 2026-10-03); both
halves overlap the live period and earlier cycles' data, and the
test half has been seen repeatedly. Comparative evidence, not
proof. B remains negative-expectancy overall in backtest; these
filters at best reshape the loss. Paper only; no order code.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest
from .config import db_path
from .cycle12 import _summarise
from .cycle24 import apply_filters, evaluate
from .cycle25 import calendar_window, split_trades
from .strategies import MeanReversion

COOLDOWN_MS = 4 * 3600 * 1000
CAP = 3


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def apply_dedup_cooldown(trades: list[dict],
                         cooldown_ms: int = COOLDOWN_MS) -> list[dict]:
    """Chronological overlay: same-symbol dedup (as live) plus a
    post-stop-loss same-symbol cooldown. Only ACCEPTED trades can
    trigger the cooldown (a blocked trade never opens, so it can
    never stop out)."""
    accepted: list[dict] = []
    for t in sorted(trades, key=lambda x: (x["entry_time"], x["symbol"],
                                           x["interval"])):
        open_now = [a for a in accepted
                    if a["exit_time"] > t["entry_time"]]
        if any(a["symbol"] == t["symbol"] for a in open_now):
            continue
        if any(a["symbol"] == t["symbol"]
               and a.get("exit_reason") == "stop_loss"
               and 0 <= t["entry_time"] - a["exit_time"] < cooldown_ms
               for a in accepted):
            continue
        accepted.append(t)
    return accepted


def _run_baseline_stream(conn, cfg, now_ms):
    raw = {}
    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            candles = dbmod.load_candles(conn, symbol, interval,
                                         limit=10 ** 9)
            candles = [c for c in candles if c.close_time <= now_ms]
            if len(candles) >= 100:
                raw[(symbol, interval)] = candles
    start, split, end = calendar_window(
        [cs[0].open_time for cs in raw.values()], now_ms)
    b = MeanReversion()
    params = dict(b.default_params)
    trades, signals, rejections = [], 0, []
    for (symbol, interval), candles in sorted(raw.items()):
        sliced = [c for c in candles if c.open_time >= start]
        res = run_backtest(sliced, b, params, cfg, gate_version="v2")
        trades.extend(res["trades"])
        signals += res["signals"]
        rejections.extend(res["rejections"])
    low_liq = sum(1 for r in rejections
                  if any("low_liquidity" in x for x in r["reasons"]))
    meta = {"signals": signals, "rejections": len(rejections),
            "low_liquidity_rejections": low_liq}
    return start, split, end, trades, meta


def run_cycle26(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    start, split, end, raw_trades, meta = _run_baseline_stream(
        conn, cfg, now_ms)

    baseline_trades = apply_filters(raw_trades, dedup=True)
    cooldown_trades = apply_dedup_cooldown(raw_trades)
    cap_trades = apply_filters(raw_trades, cap=CAP, dedup=True)

    def summarise_split(trades):
        return {half: _summarise(ts)
                for half, ts in split_trades(trades, split).items()}

    def blocked_split(accepted):
        ids = {id(t) for t in accepted}
        return summarise_split(
            [t for t in baseline_trades if id(t) not in ids])

    baseline = summarise_split(baseline_trades)
    cooldown = summarise_split(cooldown_trades)
    cap = summarise_split(cap_trades)

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("B live defaults; gate v2; common calendar window "
                   f"{_fmt_ms(start)} .. {_fmt_ms(end)}, split at "
                   f"calendar midpoint {_fmt_ms(split)}; trades "
                   "assigned to halves by entry_time; baseline = "
                   "same-symbol dedup overlay (live-v3); H1 = dedup "
                   "+ 4h post-stop-loss same-symbol cooldown; H2 = "
                   "dedup + concurrent cap 3 (diagnostic only); "
                   "fee 0.1%/side + slippage proxy; next-bar-open "
                   "fills"),
        "window": {"start": _fmt_ms(start), "split": _fmt_ms(split),
                   "end": _fmt_ms(end)},
        "stream_meta": meta,
        "b_stop_cooldown": {
            "baseline_dedup": baseline, "variant": cooldown,
            "blocked_vs_baseline": blocked_split(cooldown_trades),
            "verdict": evaluate(baseline, cooldown)},
        "b_cap3_on_dedup_diagnostic": {
            "baseline_dedup": baseline, "variant": cap,
            "blocked_vs_baseline": blocked_split(cap_trades),
            "verdict": evaluate(baseline, cap),
            "live_change_today": False,
            "note": ("diagnostic only: cap alone was rejected in "
                     "cycle #12; a pass needs its own pre-registered "
                     "adoption cycle")},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle26.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle26.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #26 検証結果（2026-12-28）: "
         "B stop_loss後クールダウン＋dedup併用cap3診断",
         "", f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         f"stream: {report['stream_meta']}", "",
         "## H1 B post-stop-loss cooldown 4h (vs dedup baseline)", "",
         "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
         "最悪24h |", "|---|---|---|---|---|---|---|"]
    h1 = report["b_stop_cooldown"]
    for half in ("train", "test"):
        L.append(_row(f"baseline(dedup) {half}",
                      h1["baseline_dedup"][half]))
        L.append(_row(f"cooldown {half}", h1["variant"][half]))
        L.append(_row(f"  blocked {half}",
                      h1["blocked_vs_baseline"][half]))
    L += ["", f"H1判定: {h1['verdict']}", "",
          "## H2 B cap3 on dedup (diagnostic only)", "",
          "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
          "最悪24h |", "|---|---|---|---|---|---|---|"]
    h2 = report["b_cap3_on_dedup_diagnostic"]
    for half in ("train", "test"):
        L.append(_row(f"baseline(dedup) {half}",
                      h2["baseline_dedup"][half]))
        L.append(_row(f"cap3+dedup {half}", h2["variant"][half]))
        L.append(_row(f"  blocked {half}",
                      h2["blocked_vs_baseline"][half]))
    L += ["", f"H2判定（診断のみ）: {h2['verdict']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle26(load_config(), "results"),
                     ensure_ascii=False, indent=2))
