"""Research cycle #28 (2026-12-30): A close-location filter + B
half-mean (z >= -1) exit.

Live observation (DB, 2026-12-30 ~13:02 UTC, trailing 24h, cycle
1784, cvl-runner active): A live-v4 3 entries / 3 exits (0 wins,
-11.45, all volume_drop_exit; BTC/ETH/SOL 15m entered the same
cycle and all exited the next), 0 open, equity 9,920.07 (cum 25,
8 wins, -79.93, all exits volume_drop_exit). The concurrent cap
fired once. B live-v3 3 entries / 7 exits (2 wins, -78.84, all
signal_exit), 0 open, equity 9,781.43 (cum 14, 4 wins, -218.57;
signal_exit 12 trades -116.33 now exceeds the stop_loss tail
2 trades -102.25). Dedup fired 0 times. D live-d1 / E live-e2
flat 10,000, 0 trades. F live-f2 18 settlements +1.0669 (2
negative), cum 288 settlements funding +14.3638 vs fees 10.0002,
equity 10,004.36, 0 rebalances, no liquidation warning. Halt:
C manual stop only; reconcile_diff 0.0 all. Audit 24h:
candidates 15 (A6/B9) / entries 6 / exits 10 / rejections 9
(low_liquidity 8 = A2/B6, concurrent_cap 1, same_symbol_dedup 0)
/ no_signal skips 2,421 / collect_error 10 (Binance -1003
shared-IP ban) / runner cycles 69. Total equity (A/B/D/E/F)
49,705.86 vs ~49,720.42 yesterday.

Two hypotheses, fixed BEFORE running (trial ledger 37 -> 39).
Common method: calendar-aligned window/split as cycle #25-#27
(common window from the latest series start, split at calendar
midpoint, trades assigned by entry_time), gate v2, fee 0.1%/side
+ slippage proxy, next-bar-open fills. Each baseline is the
CURRENT live configuration including its overlay (A: cap3;
B: same-symbol dedup); each variant applies the same overlay.

H1 (A close-location filter, adoption-eligible): require the
signal bar to close in the upper half of its own range,
(close-low)/(high-low) >= 0.5 (one variant only; no other
threshold tried). Rationale: today's 3 simultaneous breakouts
all faded into an immediate volume_drop_exit, and every A exit
to date is a volume_drop_exit. A breakout bar that already gave
back the lower half of its range by the close is a different
axis from the rejected extension cap (#27, distance above the
previous high): this measures intrabar fade, not extension.
Implemented as optional param min_close_location (default off).
H2 (B half-mean exit, adoption-eligible): exit when the z-score
reverts to -1.0 (halfway from the -2.0 entry threshold to the
mean) instead of waiting for close >= SMA20 (z >= 0). One
variant only; no other exit_z tried. Rationale: B's cumulative
signal_exit PnL (-116.33 over 12 trades) now exceeds its
stop_loss tail (-102.25 over 2), i.e. waiting for the full
mean reversion gives back the partial bounce and pays round-trip
costs on top. Distinct from entry-side filters (#3/#26/#27):
this changes only the exit. Implemented as optional param
exit_z (default off).

Adoption criteria for EACH hypothesis (ALL required, same 5 as
#24-#27, vs its live-configuration baseline):
  1. test net PnL improves
  2. test expectancy per trade improves
  3. test trades >= 50% of baseline
  4. train expectancy per trade improves
  5. train net PnL improves
Pass -> enable the param in runner.strategy_params for that
strategy only and restart it under a fresh version label / 10,000
(A live-v5 / B live-v4; old record kept separate). Fail -> live
unchanged for that strategy. No other variant of either idea
(other close-location thresholds, other exit_z values) is tried.

Caveats: common window is short (~88 days from 2026-10-03); both
halves overlap the live period and earlier cycles' data, and the
test half has been seen repeatedly. Comparative evidence, not
proof. A/B remain negative-expectancy overall in backtest; these
changes at best reshape the loss. Paper only; no order code.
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

A_MIN_CLOSE_LOCATION = 0.5
B_EXIT_Z = -1.0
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


def run_cycle28(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    start, split, end, series = _load_window_series(conn, cfg, now_ms)

    def summarise_split(trades):
        return {half: _summarise(ts)
                for half, ts in split_trades(trades, split).items()}

    # H1: A live params (volume_persistence=1) + cap3 overlay,
    # variant adds the close-location >= 0.5 filter.
    a = MomentumBreakout()
    a_base_params = dict(a.default_params, volume_persistence=1)
    a_var_params = dict(a_base_params,
                        min_close_location=A_MIN_CLOSE_LOCATION)
    a_base_raw, a_base_meta = _run_stream(series, cfg, a, a_base_params)
    a_var_raw, a_var_meta = _run_stream(series, cfg, a, a_var_params)
    a_baseline = summarise_split(apply_filters(a_base_raw, cap=A_CAP))
    a_variant = summarise_split(apply_filters(a_var_raw, cap=A_CAP))

    # H2: B live defaults + dedup overlay, variant exits at z >= -1.
    b = MeanReversion()
    b_base_params = dict(b.default_params)
    b_var_params = dict(b_base_params, exit_z=B_EXIT_Z)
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
                   "+ min_close_location=0.5; H2 B live defaults + "
                   "dedup overlay vs + exit_z=-1.0; fee 0.1%/side "
                   "+ slippage proxy; next-bar-open fills"),
        "window": {"start": _fmt_ms(start), "split": _fmt_ms(split),
                   "end": _fmt_ms(end)},
        "a_close_location": {
            "baseline_meta": a_base_meta, "variant_meta": a_var_meta,
            "baseline_cap3": a_baseline, "variant": a_variant,
            "verdict": evaluate(a_baseline, a_variant)},
        "b_half_mean_exit": {
            "baseline_meta": b_base_meta, "variant_meta": b_var_meta,
            "baseline_dedup": b_baseline, "variant": b_variant,
            "verdict": evaluate(b_baseline, b_variant)},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle28.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle28.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #28 検証結果（2026-12-30）: "
         "A終値位置フィルター＋B半分回帰exit",
         "", f"生成: {report['generated_at']}",
         f"方法: {report['method']}", ""]
    for title, key, base_label in (
            ("H1 A close-location >= 0.5 (vs cap3 baseline)",
             "a_close_location", "baseline(cap3)"),
            ("H2 B half-mean exit z >= -1.0 (vs dedup baseline)",
             "b_half_mean_exit", "baseline(dedup)")):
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
    print(json.dumps(run_cycle28(load_config(), "results"),
                     ensure_ascii=False, indent=2))
