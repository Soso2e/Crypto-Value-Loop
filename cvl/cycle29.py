"""Research cycle #29 (2027-01-02): B simultaneous-batch entry cap +
A earlier volume-drop exit.

Note on numbering/dates: cycle #28 was 2026-12-30; the 12-31 and
01-01 improvement runs did not complete (code execution stopped),
so this is the next completed cycle and keeps the next number, #29.
No hypothesis from those incomplete runs is reused or claimed.

Live observation (DB, 2027-01-02 ~13:02 UTC, trailing 24h, cycle
2023, cvl-runner active): A live-v5 0 entries / 0 exits, equity
10,003.40 (cum 11, 4 wins, +3.40, all exits volume_drop_exit).
B live-v3 11 entries / 10 exits (4 wins, -191.24; signal_exit 5
trades +30.16, stop_loss 5 trades -221.40), 1 open (BTC 1h),
equity 9,443.76 (cum 37 closed, 14 wins, -525.91; signal_exit 29
trades -153.52 / stop_loss 8 trades -372.39). Four B entries fired
in the same cycle across BTC/ETH/SOL/XRP 15m and ALL FOUR stopped
out (-178.75 combined); a fifth stop (ETH 1h, -42.65) followed.
D live-d1 FIRST trades: BTC/ETH/SOL 1d entered 2027-01-02 00:02
UTC, equity 9,783.60 (unrealised -216.40, 0 closed). E live-e2:
ETH 1d (01-01) + BTC 1d (01-02) open, equity 9,859.21
(unrealised -140.79, 0 closed). BNB 1d signalled for both D and E
but was rejected low_liquidity in 42 consecutive cycles each
(hourly_quote_volume=324,981 < 1,000,000, gate v2) -- the same
closed daily bar re-evaluated every 15m cycle. F live-f2 18
settlements -0.4363 (11 negative), cum 342 settlements funding
+15.9780 vs fees 10.0002, equity 10,005.98, 0 rebalances, no
liquidation warning. Halt: C manual stop only; reconcile_diff 0.0
all. Audit 24h: candidates 170 (A1/B81/D45/E43) / entries 15 /
exits 10 / rejections 155 (low_liquidity 142 = D42/E42/B57/A1,
same_symbol_dedup 13) / no_signal skips 2,027 / collect_error 17
(Binance -1003 shared-IP ban) / funding_collect_error 12 / runner
cycles 72. Total equity (A/B/D/E/F) 49,095.95 vs 49,676.50 at the
start of the 24h window (-580.55, mostly B realised + D/E
unrealised on their first entries).

Two hypotheses, fixed BEFORE running (trial ledger 39 -> 41).
Common method: calendar-aligned window/split as cycles #25-#28
(common window from the latest series start, split at calendar
midpoint, trades assigned by entry_time), gate v2, fee 0.1%/side
+ slippage proxy, next-bar-open fills. Each baseline is the
CURRENT live configuration including its overlay (A: volume
persistence + close-location 0.5 + cap3; B: same-symbol dedup);
each variant applies the same overlay.

H1 (B simultaneous-batch cap 2, adoption-eligible): accept at
most 2 B entries sharing the same entry_time (batch), in
(entry_time, symbol, interval) order, on top of the dedup overlay.
One variant only; no other batch size tried. Rationale: today's
loss was a correlated batch -- 4 symbols signalling in the same
cycle is a market-wide dip, not 4 independent oversold readings,
and all 4 stopped out. This is distinct from the rejected
concurrent-position caps (#12/#26), which limit total open count
regardless of entry timing; this limits only same-timestamp
correlated entries. If adopted, the runner implements it as at
most 2 new B entries per runner cycle, with a same-candle
rejection memory so a batch-blocked signal is not re-entered on
the next 15m cycle off the same closed bar.
H2 (A volume-drop exit ratio 0.4 -> 0.6, adoption-eligible):
exit when bar volume falls to <= 60% of entry (signal-bar)
volume instead of <= 40%. One variant only; no other ratio
tried. Rationale: every A exit to date (live-v5 11/11, and all
prior versions) is a volume_drop_exit, and cycle #1 showed
removing the exit worsens test PnL -- the exit is a loss-
suppression device whose only free parameter has never been
varied. A more sensitive threshold exits earlier into the fade.
Implemented in backtest via exit_cfg_override; if adopted, the
runner gets a per-strategy exit_cfg override in config.

Adoption criteria for EACH hypothesis (ALL required, same 5 as
#24-#28, vs its live-configuration baseline):
  1. test net PnL improves
  2. test expectancy per trade improves
  3. test trades >= 50% of baseline
  4. train expectancy per trade improves
  5. train net PnL improves
Pass -> implement for that strategy only and restart it under a
fresh version label / 10,000 (B live-v4 / A live-v6; old record
kept separate). Fail -> live unchanged for that strategy.

Caveats: common window is short (~91 days from 2026-10-03); both
halves overlap the live period and earlier cycles' data, and the
test half has been seen repeatedly. Comparative evidence, not
proof. A/B remain negative-expectancy overall in backtest; these
changes at best reshape the loss. D/E first live entries are
observation only today -- no D/E parameter is touched on the
basis of one day. Paper only; no order code.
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
from .cycle25 import split_trades
from .cycle28 import _load_window_series, _run_stream
from .strategies import MeanReversion, MomentumBreakout

B_BATCH_CAP = 2
A_VOLUME_DROP_RATIO = 0.6
A_CAP = 3


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def apply_batch_cap(trades: list[dict], batch_cap: int) -> list[dict]:
    """Accept at most `batch_cap` trades per entry_time, in
    (entry_time, symbol, interval) order. Pure overlay."""
    accepted: list[dict] = []
    counts: dict[int, int] = {}
    for t in sorted(trades, key=lambda x: (x["entry_time"], x["symbol"],
                                           x["interval"])):
        n = counts.get(t["entry_time"], 0)
        if n >= batch_cap:
            continue
        counts[t["entry_time"]] = n + 1
        accepted.append(t)
    return accepted


def _run_stream_exit(series, cfg, strategy, params, exit_cfg):
    trades, signals, rejections = [], 0, []
    for (_symbol, _interval), candles in sorted(series.items()):
        res = run_backtest(candles, strategy, params, cfg,
                           gate_version="v2",
                           exit_cfg_override=exit_cfg)
        trades.extend(res["trades"])
        signals += res["signals"]
        rejections.extend(res["rejections"])
    low_liq = sum(1 for r in rejections
                  if any("low_liquidity" in x for x in r["reasons"]))
    meta = {"signals": signals, "rejections": len(rejections),
            "low_liquidity_rejections": low_liq}
    return trades, meta


def run_cycle29(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    start, split, end, series = _load_window_series(conn, cfg, now_ms)

    def summarise_split(trades):
        return {half: _summarise(ts)
                for half, ts in split_trades(trades, split).items()}

    # H1: B live defaults + dedup overlay, variant adds batch cap 2.
    b = MeanReversion()
    b_raw, b_meta = _run_stream(series, cfg, b, dict(b.default_params))
    b_dedup = apply_filters(b_raw, dedup=True)
    b_baseline = summarise_split(b_dedup)
    b_variant = summarise_split(apply_batch_cap(b_dedup, B_BATCH_CAP))

    # H2: A live params (volume_persistence + close-location) + cap3
    # overlay, variant raises volume_drop_ratio 0.4 -> 0.6.
    a = MomentumBreakout()
    a_params = dict(a.default_params, volume_persistence=1,
                    min_close_location=0.5)
    a_base_raw, a_base_meta = _run_stream(series, cfg, a, a_params)
    a_exit_cfg = dict(a.exit_cfg,
                      volume_drop_ratio=A_VOLUME_DROP_RATIO)
    a_var_raw, a_var_meta = _run_stream_exit(
        series, cfg, a, a_params, a_exit_cfg)
    a_baseline = summarise_split(apply_filters(a_base_raw, cap=A_CAP))
    a_variant = summarise_split(apply_filters(a_var_raw, cap=A_CAP))

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("gate v2; common calendar window "
                   f"{_fmt_ms(start)} .. {_fmt_ms(end)}, split at "
                   f"calendar midpoint {_fmt_ms(split)}; trades "
                   "assigned to halves by entry_time; H1 B dedup "
                   "overlay vs + batch cap 2 per entry_time; H2 A "
                   "live params + cap3 overlay vs + volume_drop_"
                   "ratio 0.6 (baseline 0.4); fee 0.1%/side "
                   "+ slippage proxy; next-bar-open fills"),
        "window": {"start": _fmt_ms(start), "split": _fmt_ms(split),
                   "end": _fmt_ms(end)},
        "b_batch_cap": {
            "baseline_meta": b_meta,
            "baseline_dedup": b_baseline, "variant": b_variant,
            "verdict": evaluate(b_baseline, b_variant)},
        "a_volume_drop_ratio": {
            "baseline_meta": a_base_meta, "variant_meta": a_var_meta,
            "baseline_cap3": a_baseline, "variant": a_variant,
            "verdict": evaluate(a_baseline, a_variant)},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle29.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle29.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #29 検証結果（2027-01-02）: "
         "B同時バッチ上限2＋A出来高減少exit比率0.6",
         "", f"生成: {report['generated_at']}",
         f"方法: {report['method']}", ""]
    for title, key, base_label in (
            ("H1 B batch cap 2 per entry_time (vs dedup baseline)",
             "b_batch_cap", "baseline(dedup)"),
            ("H2 A volume_drop_ratio 0.6 (vs cap3 baseline, ratio 0.4)",
             "a_volume_drop_ratio", "baseline(cap3)")):
        h = report[key]
        L += [f"## {title}", ""]
        if "baseline_meta" in h:
            L.append(f"stream baseline: {h['baseline_meta']}"
                     + (f" / variant: {h['variant_meta']}"
                        if "variant_meta" in h else ""))
            L.append("")
        L += ["| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
              "最悪24h |", "|---|---|---|---|---|---|---|"]
        base = h["baseline_dedup"] if "baseline_dedup" in h \
            else h["baseline_cap3"]
        for half in ("train", "test"):
            L.append(_row(f"{base_label} {half}", base[half]))
            L.append(_row(f"variant {half}", h["variant"][half]))
        L += ["", f"判定: {h['verdict']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle29(load_config(), "results"),
                     ensure_ascii=False, indent=2))
