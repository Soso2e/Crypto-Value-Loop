"""Research cycle #24 (2026-12-26): same-symbol dedup for B and A.

Live observation (DB, 2026-12-26 12:54 UTC, trailing 24h, cycle
1493, cvl-runner active): A live-v4 2 entries / 2 exits (0 wins,
-20.55, both volume_drop_exit), equity 9,956.31 (cum 15, 5 wins,
-43.69). B live-v2 9 entries / 8 exits (1 win, -45.20, all
signal_exit), 1 open (SOL 1h), equity 9,715.56 (cum 144, 79 wins,
-286.57; signal_exit +195.83 / stop_loss -509.72 / take_profit
+27.32). At 03:24 UTC B entered 5 symbols at once (all 15m, all
closed negative, -38.23 combined); later ETH 1h and SOL 1h entries
overlapped still-open ETH/SOL 15m positions, i.e. the same symbol
was held twice across intervals (7 concurrent at the peak). D
live-d1 / E live-e2 flat 10,000, 0 trades. F live-f2 18
settlements +0.5784, cum 216 settlements funding +12.3686 vs fees
10.0002, equity 10,002.37, 0 rebalances, no liquidation warning.
Halt: C manual stop only; reconcile_diff 0.0 all. Audit 24h:
candidates 32 (A3/B29) / entries 11 / exits 10 / rejections 21
(all low_liquidity, A1/B20; concurrent_cap 0) / no_signal skips
2,322 / collect_error 0 / runner cycles 68.

The B concurrent cap was already tested and rejected in cycle #12
(train expectancy worsened); it is NOT re-tried here. What has not
been tested is the narrower rule the live overlap points at: one
open position per symbol per strategy, across intervals (the
runner currently dedups only per (symbol, interval)).

Two hypotheses, fixed BEFORE running (trial ledger 29 -> 31):

H1 (B same-symbol dedup): B live default params, gate v2, 50/50
split per series. Variant = baseline trade stream filtered
chronologically (entry_time, then symbol, then interval) accepting
a trade only if no accepted trade of the SAME symbol (any interval)
is still open (exit_time > entry_time). Per-trade PnL unchanged
(first-order overlay, as in #12/#21/#23).
H2 (A cap3 + same-symbol dedup): A live-v4 params
(volume_persistence=1), gate v2, 50/50 split. Baseline = cap=3
overlay (#21, live). Variant = cap=3 AND same-symbol dedup applied
simultaneously in the same chronological pass (mirrors a runner
that checks both after the risk gate).

Adoption criteria for EACH hypothesis (ALL required, #23 level):
  1. test net PnL improves vs baseline
  2. test expectancy per trade improves
  3. test trades >= 50% of baseline
  4. train expectancy per trade improves
  5. train net PnL improves
Pass for a strategy -> implement runner.strategy_same_symbol_dedup
for that strategy and restart it under a fresh version label /
10,000 account (old record kept separate). Fail -> live unchanged
for that strategy. No other dedup variant (e.g. per-interval-group
or symbol subsets) is tried.

Caveats: intraday history is short (15m from 2026-10, 1h from
2026-05); the test half overlaps the live period and was used in
earlier cycles. Comparative evidence, not proof. A/B remain
negative-expectancy overall in backtest; dedup at best removes a
correlated-duplicate slice. Paper only; no order code.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest
from .config import db_path
from .cycle12 import _load_series, _summarise
from .strategies import MeanReversion, MomentumBreakout

A_CAP = 3


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _run_half(series, cfg, strategy, params, half):
    trades = []
    for (symbol, interval), (train, test, _idx) in sorted(series.items()):
        candles = test if half == "test" else train
        res = run_backtest(candles, strategy, params, cfg,
                           gate_version="v2")
        trades.extend(res["trades"])
    return trades


def apply_filters(trades: list[dict], cap: int | None = None,
                  dedup: bool = False) -> list[dict]:
    """Chronological overlay: accept while under `cap` concurrent and
    (if dedup) no accepted same-symbol trade is still open."""
    accepted: list[dict] = []
    for t in sorted(trades, key=lambda x: (x["entry_time"], x["symbol"],
                                           x["interval"])):
        open_now = [a for a in accepted
                    if a["exit_time"] > t["entry_time"]]
        if cap is not None and len(open_now) >= cap:
            continue
        if dedup and any(a["symbol"] == t["symbol"] for a in open_now):
            continue
        accepted.append(t)
    return accepted


def evaluate(baseline: dict, variant: dict) -> dict:
    """baseline/variant: {half: summary}. Pre-registered criteria."""
    checks = {
        "test_pnl_improves":
            variant["test"]["net_pnl"] > baseline["test"]["net_pnl"],
        "test_expectancy_improves":
            variant["test"]["expectancy"] > baseline["test"]["expectancy"],
        "test_trades_at_least_half":
            variant["test"]["trades"] >= 0.5 * baseline["test"]["trades"],
        "train_expectancy_improves":
            variant["train"]["expectancy"]
            > baseline["train"]["expectancy"],
        "train_pnl_improves":
            variant["train"]["net_pnl"] > baseline["train"]["net_pnl"],
    }
    return {"checks": checks, "adopt": all(checks.values())}


def _blocked_summary(trades, accepted):
    ids = {id(t) for t in accepted}
    return _summarise([t for t in trades if id(t) not in ids])


def run_cycle24(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = _load_series(conn, cfg, now_ms)

    b = MeanReversion()
    b_base, b_var, b_blocked = {}, {}, {}
    for half in ("train", "test"):
        trades = _run_half(series, cfg, b, dict(b.default_params), half)
        accepted = apply_filters(trades, dedup=True)
        b_base[half] = _summarise(trades)
        b_var[half] = _summarise(accepted)
        b_blocked[half] = _blocked_summary(trades, accepted)

    a = MomentumBreakout()
    a_params = dict(a.default_params, volume_persistence=1)
    a_base, a_var, a_blocked = {}, {}, {}
    for half in ("train", "test"):
        trades = _run_half(series, cfg, a, a_params, half)
        cap_only = apply_filters(trades, cap=A_CAP)
        both = apply_filters(trades, cap=A_CAP, dedup=True)
        a_base[half] = _summarise(cap_only)
        a_var[half] = _summarise(both)
        a_blocked[half] = _blocked_summary(cap_only, both)

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("H1: B live defaults, variant = same-symbol dedup "
                   "overlay; H2: A live-v4 params, baseline = cap3, "
                   "variant = cap3 + same-symbol dedup simultaneous; "
                   "gate v2; 50/50 split per series; fee 0.1%/side + "
                   "slippage proxy; next-bar-open fills"),
        "b_dedup": {"baseline": b_base, "variant": b_var,
                    "blocked_by_dedup": b_blocked,
                    "verdict": evaluate(b_base, b_var)},
        "a_cap3_dedup": {"cap": A_CAP, "baseline_cap3": a_base,
                         "variant_cap3_dedup": a_var,
                         "blocked_by_dedup": a_blocked,
                         "verdict": evaluate(a_base, a_var)},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle24.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle24.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #24 検証結果（2026-12-26）: "
         "同銘柄重複禁止（B / A上限3併用）", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         "## H1 B same-symbol dedup", "",
         "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
         "最悪24h |", "|---|---|---|---|---|---|---|"]
    h1 = report["b_dedup"]
    for half in ("train", "test"):
        L.append(_row(f"baseline {half}", h1["baseline"][half]))
        L.append(_row(f"dedup {half}", h1["variant"][half]))
        L.append(_row(f"  blocked {half}", h1["blocked_by_dedup"][half]))
    L += ["", f"H1判定: {h1['verdict']}", "",
          "## H2 A cap3 + same-symbol dedup", "",
          "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
          "最悪24h |", "|---|---|---|---|---|---|---|"]
    h2 = report["a_cap3_dedup"]
    for half in ("train", "test"):
        L.append(_row(f"cap3 {half}", h2["baseline_cap3"][half]))
        L.append(_row(f"cap3+dedup {half}",
                      h2["variant_cap3_dedup"][half]))
        L.append(_row(f"  blocked {half}", h2["blocked_by_dedup"][half]))
    L += ["", f"H2判定: {h2['verdict']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle24(load_config(), "results"),
                     ensure_ascii=False, indent=2))
