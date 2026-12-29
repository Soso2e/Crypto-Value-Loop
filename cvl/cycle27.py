"""Research cycle #27 (2026-12-29): A breakout-extension cap + B
uptick confirmation.

Live observation (DB, 2026-12-29 ~13:01 UTC, trailing 24h, cycle
1715, cvl-runner active): A live-v4 5 entries / 5 exits (1 win,
-27.07, all volume_drop_exit), 0 open, equity 9,931.52 (cum 22,
8 wins, -68.48, all exits volume_drop_exit). The concurrent cap
fired once. B live-v3 4 entries (all 15m, ETH/XRP/BTC/SOL, all
still open) / 2 exits (0 wins, -25.29, both signal_exit), equity
~9,785.60 marked (cum 7 closed, 2 wins, -139.73; signal_exit
5 trades -37.49, stop_loss 2 trades -102.25). Dedup fired 0 times
today. D live-d1 / E live-e2 flat 10,000, 0 trades. F live-f2 18
settlements +0.5016 (5 negative), cum 270 settlements funding
+13.2969 vs fees 10.0002, equity 10,003.30, 0 rebalances, no
liquidation warning. Halt: C manual stop only; reconcile_diff 0.0
all. Audit 24h: candidates 20 (A8/B12) / entries 9 / exits 7 /
rejections 11 (low_liquidity 10 = A2/B8, concurrent_cap 1,
same_symbol_dedup 0) / no_signal skips 2,755 / collect_error 18
(Binance -1003 shared-IP ban) / funding_collect_error 8 / runner
cycles ~80. Total equity (A/B/D/E/F) ~49,720.42 vs 49,818.26
yesterday (B marked-to-market, so it moves intra-cycle).

Two hypotheses, fixed BEFORE running (trial ledger 35 -> 37).
Common method: calendar-aligned window/split as cycle #25/#26
(common window from the latest series start, split at calendar
midpoint, trades assigned by entry_time), gate v2, fee 0.1%/side
+ slippage proxy, next-bar-open fills. Each baseline is the
CURRENT live configuration including its overlay (A: cap3;
B: same-symbol dedup); each variant applies the same overlay to
the filtered signal stream. Per-trade PnL of surviving trades is
recomputed by the backtest engine (entry filter changes which
signals are taken, so replacement trades inside a series are
modelled, unlike a pure overlay).

H1 (A breakout-extension cap, adoption-eligible): skip A signals
whose close is already >1% above the previous 24-bar high (one
variant only, 1% fixed here as roughly one third of the 3% stop;
no other extension value tried). Rationale: every A exit so far
is a volume_drop_exit and today's 5 trades netted -27.07 with
1 win -- breakouts that are already extended at the signal close
may be the ones that fade immediately. Implemented as optional
strategy param max_breakout_extension_pct (default off).
H2 (B uptick confirmation, adoption-eligible): require the B
signal bar to close above the previous bar's close (one variant
only). Rationale: B keeps buying dips that are still falling
(today 4 same-cluster 15m entries still open, exits negative;
cum stop_loss tail -102.25). Waiting for the first uptick is the
cheapest "fall has paused" confirmation. Implemented as optional
strategy param require_uptick (default off). Distinct from the
rejected volume-shock condition (#3) and post-stop cooldown
(#26): this conditions on price direction at entry, not volume
or exit history.

Adoption criteria for EACH hypothesis (ALL required, same 5 as
#24/#25/#26, vs its live-configuration baseline):
  1. test net PnL improves
  2. test expectancy per trade improves
  3. test trades >= 50% of baseline
  4. train expectancy per trade improves
  5. train net PnL improves
Pass -> enable the param in runner.strategy_params for that
strategy only and restart it under a fresh version label / 10,000
(A live-v5 / B live-v4; old record kept separate). Fail -> live
unchanged for that strategy. No other variant of either filter
(other extension values, green-bar or RSI-rising confirmation)
is tried.

Caveats: common window is short (~87 days from 2026-10-03); both
halves overlap the live period and earlier cycles' data, and the
test half has been seen repeatedly. Comparative evidence, not
proof. A/B remain negative-expectancy overall in backtest; these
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
from .strategies import MeanReversion, MomentumBreakout

A_EXTENSION_PCT = 0.01
A_CAP = 3


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _load_window_series(conn, cfg, now_ms):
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
    series = {k: [c for c in cs if c.open_time >= start]
              for k, cs in raw.items()}
    return start, split, end, series


def _run_stream(series, cfg, strategy, params):
    trades, signals, rejections = [], 0, []
    for (_symbol, _interval), candles in sorted(series.items()):
        res = run_backtest(candles, strategy, params, cfg,
                           gate_version="v2")
        trades.extend(res["trades"])
        signals += res["signals"]
        rejections.extend(res["rejections"])
    low_liq = sum(1 for r in rejections
                  if any("low_liquidity" in x for x in r["reasons"]))
    meta = {"signals": signals, "rejections": len(rejections),
            "low_liquidity_rejections": low_liq}
    return trades, meta


def run_cycle27(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    start, split, end, series = _load_window_series(conn, cfg, now_ms)

    def summarise_split(trades):
        return {half: _summarise(ts)
                for half, ts in split_trades(trades, split).items()}

    # H1: A live params (volume_persistence=1) + cap3 overlay,
    # variant adds the 1% breakout-extension cap.
    a = MomentumBreakout()
    a_base_params = dict(a.default_params, volume_persistence=1)
    a_var_params = dict(a_base_params,
                        max_breakout_extension_pct=A_EXTENSION_PCT)
    a_base_raw, a_base_meta = _run_stream(series, cfg, a, a_base_params)
    a_var_raw, a_var_meta = _run_stream(series, cfg, a, a_var_params)
    a_baseline = summarise_split(apply_filters(a_base_raw, cap=A_CAP))
    a_variant = summarise_split(apply_filters(a_var_raw, cap=A_CAP))

    # H2: B live defaults + dedup overlay, variant adds uptick.
    b = MeanReversion()
    b_base_params = dict(b.default_params)
    b_var_params = dict(b_base_params, require_uptick=1)
    b_base_raw, b_base_meta = _run_stream(series, cfg, b, b_base_params)
    b_var_raw, b_var_meta = _run_stream(series, cfg, b, b_var_params)
    b_baseline = summarise_split(apply_filters(b_base_raw, dedup=True))
    b_variant = summarise_split(apply_filters(b_var_raw, dedup=True))

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("gate v2; common calendar window "
                   f"{_fmt_ms(start)} .. {_fmt_ms(end)}, split at "
                   f"calendar midpoint {_fmt_ms(split)}; trades "
                   "assigned to halves by entry_time; H1 A live "
                   "params (volume_persistence=1) + cap3 overlay vs "
                   "+ max_breakout_extension_pct=0.01; H2 B live "
                   "defaults + dedup overlay vs + require_uptick; "
                   "fee 0.1%/side + slippage proxy; next-bar-open "
                   "fills"),
        "window": {"start": _fmt_ms(start), "split": _fmt_ms(split),
                   "end": _fmt_ms(end)},
        "a_extension_cap": {
            "baseline_meta": a_base_meta, "variant_meta": a_var_meta,
            "baseline_cap3": a_baseline, "variant": a_variant,
            "verdict": evaluate(a_baseline, a_variant)},
        "b_uptick": {
            "baseline_meta": b_base_meta, "variant_meta": b_var_meta,
            "baseline_dedup": b_baseline, "variant": b_variant,
            "verdict": evaluate(b_baseline, b_variant)},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle27.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle27.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #27 検証結果（2026-12-29）: "
         "Aブレイク伸び上限1%＋B上向き足確認",
         "", f"生成: {report['generated_at']}",
         f"方法: {report['method']}", ""]
    for title, key, base_label in (
            ("H1 A breakout-extension cap 1% (vs cap3 baseline)",
             "a_extension_cap", "baseline(cap3)"),
            ("H2 B uptick confirmation (vs dedup baseline)",
             "b_uptick", "baseline(dedup)")):
        h = report[key]
        L += [f"## {title}", "",
              f"stream baseline: {h['baseline_meta']} / "
              f"variant: {h['variant_meta']}", "",
              "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
              "最悪24h |", "|---|---|---|---|---|---|---|"]
        base = h["baseline_cap3"] if "baseline_cap3" in h \
            else h["baseline_dedup"]
        for half in ("train", "test"):
            L.append(_row(f"{base_label} {half}", base[half]))
            L.append(_row(f"variant {half}", h["variant"][half]))
        L += ["", f"判定: {h['verdict']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle27(load_config(), "results"),
                     ensure_ascii=False, indent=2))
