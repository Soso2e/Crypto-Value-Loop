"""Research cycle #23 (2026-12-25): A cap-blocked trade quality +
B 15m-only restriction.

Live observation (DB, 2026-12-25 13:01 UTC, trailing 24h, cycle
1426, cvl-runner active): A live-v4 6 entries / 7 exits (3 wins,
+3.72, all volume_drop_exit), equity 9,976.86 (cum 13, 5 wins,
-23.14). The cycle #21 concurrent cap fired live for the first
time: 2 concurrent_cap rejections (XRP/DOGE 15m, 2026-12-24
15:32 UTC) after a 3-entry cluster that all closed negative
(-10.48/-11.54/-6.40). B live-v2 2 entries / 2 exits (2 wins,
+31.17, both 15m signal_exit), equity 9,758.62 (cum 136, 78
wins, -241.38; signal_exit +241.03 / stop_loss -509.72 /
take_profit +27.32). Live B by interval (cum): 15m 116 trades
-119.02 (-1.03/trade) vs 1h 20 trades -122.35 (-6.12/trade).
D live-d1 / E live-e2 flat 10,000, 0 trades. F live-f2 18
settlements +1.0357, cum 198 settlements funding +11.7902 vs
fees 10.0002, equity 10,001.79, 0 rebalances, no liquidation
warning. Halt: C manual stop only; reconcile_diff 0.0 all.
Audit 24h: candidates 14 (A12/B2) / entries 8 / exits 9 /
rejections 6 (A low_liquidity 4, A concurrent_cap 2) /
no_signal skips 2,372 / collect_error 5 (Binance -1003
shared-IP ban) / runner cycles 67.

Two hypotheses, fixed BEFORE running (trial ledger 27 -> 29):

H1 (A cap-blocked quality, diagnostic): the trades the cap=3
overlay blocks are worse than the trades it accepts -- i.e. the
cap is not only tail truncation, it also selects against the
latecomers of a correlated cluster. Method: A live-v4 params
(volume_persistence=1), gate v2, 50/50 split per series;
baseline stream split by apply_cap into accepted vs blocked.
Criteria for "blocked are worse" (ALL required): blocked
expectancy < accepted expectancy in train AND test, and blocked
net PnL < 0 in train AND test (4 checks). Either outcome
changes nothing live today (cap already adopted in #21; a fail
means the cap's value is tail-only, a pass adds a selection
reading). No other cap value is tried.

H2 (B 15m-only): restricting B to the 15m interval (dropping
1h) improves B, as the live interval split suggests. Exactly
one variant; no other interval/symbol subset is tried. Method:
B live default params, gate v2, 50/50 split per series; variant
= baseline trades with interval == "15m" (per-trade PnL
unchanged; first-order overlay, not a single-account
re-simulation -- dropping 1h cannot change 15m fills in the
engine, only shared-balance sizing, which the baseline engine
does not model across series anyway).
  Adoption criteria (ALL required, #12/#21 level + train net):
    1. test net PnL improves vs baseline
    2. test expectancy per trade improves
    3. test trades >= 50% of baseline
    4. train expectancy per trade improves
    5. train net PnL improves
  Pass -> implement runner.strategy_intervals (B=["15m"]) and
  B live-v3 fresh 10,000 (live-v2 record kept separate).
  Fail -> live unchanged; the live interval split is then
  recorded as not corroborated by backtest.

Caveats: intraday history is short (15m from 2026-10, 1h from
2026-05, so per-series 50/50 splits cover different calendar
windows per interval); the test half overlaps the live period
and was used in STEP 2 / earlier cycles. Comparative evidence,
not proof. B remains negative-expectancy overall in backtest;
H2 at best removes its worst slice. Paper only; no order code.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest
from .config import db_path
from .cycle12 import _load_series, _summarise, apply_cap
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


def split_cap(trades: list[dict], cap: int) -> tuple[list[dict], list[dict]]:
    """(accepted, blocked) under the chronological cap overlay."""
    accepted = apply_cap(trades, cap)
    accepted_ids = {id(t) for t in accepted}
    blocked = [t for t in trades if id(t) not in accepted_ids]
    return accepted, blocked


def evaluate_blocked(accepted: dict, blocked: dict) -> dict:
    """accepted/blocked: {half: summary}. Pre-registered criteria."""
    checks = {}
    for half in ("train", "test"):
        checks[f"{half}_blocked_expectancy_lower"] = (
            blocked[half]["expectancy"] < accepted[half]["expectancy"])
        checks[f"{half}_blocked_net_negative"] = (
            blocked[half]["net_pnl"] < 0)
    return {"checks": checks,
            "blocked_are_worse": all(checks.values()),
            "live_change_today": False,
            "note": "cap already adopted in cycle #21; diagnostic only"}


def evaluate_b15m(baseline: dict, variant: dict) -> dict:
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


def run_cycle23(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = _load_series(conn, cfg, now_ms)

    a = MomentumBreakout()
    a_params = dict(a.default_params, volume_persistence=1)
    accepted, blocked = {}, {}
    for half in ("train", "test"):
        trades = _run_half(series, cfg, a, a_params, half)
        acc, blk = split_cap(trades, A_CAP)
        accepted[half], blocked[half] = _summarise(acc), _summarise(blk)

    b = MeanReversion()
    b_params = dict(b.default_params)
    baseline, variant, by_interval = {}, {}, {}
    for half in ("train", "test"):
        trades = _run_half(series, cfg, b, b_params, half)
        baseline[half] = _summarise(trades)
        variant[half] = _summarise(
            [t for t in trades if t["interval"] == "15m"])
        by_interval[half] = {
            iv: _summarise([t for t in trades if t["interval"] == iv])
            for iv in ("15m", "1h")}

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("H1: A live-v4 params + cap3 overlay split into "
                   "accepted/blocked; H2: B live defaults, variant = "
                   "15m trades only; gate v2; 50/50 split per series; "
                   "fee 0.1%/side + slippage proxy; next-bar-open fills"),
        "a_cap_blocked": {"cap": A_CAP, "accepted": accepted,
                          "blocked": blocked,
                          "verdict": evaluate_blocked(accepted, blocked)},
        "b_15m_only": {"baseline": baseline, "variant_15m": variant,
                       "by_interval": by_interval,
                       "verdict": evaluate_b15m(baseline, variant)},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle23.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle23.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #23 検証結果（2026-12-25）: "
         "A上限ブロック取引の質とB 15m限定", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         "## H1 A cap=3 accepted vs blocked", "",
         "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
         "最悪24h |", "|---|---|---|---|---|---|---|"]
    h1 = report["a_cap_blocked"]
    for half in ("train", "test"):
        L.append(_row(f"accepted {half}", h1["accepted"][half]))
        L.append(_row(f"blocked {half}", h1["blocked"][half]))
    L += ["", f"H1判定: {h1['verdict']}", "",
          "## H2 B 15m限定", "",
          "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
          "最悪24h |", "|---|---|---|---|---|---|---|"]
    h2 = report["b_15m_only"]
    for half in ("train", "test"):
        L.append(_row(f"baseline {half}", h2["baseline"][half]))
        L.append(_row(f"15m-only {half}", h2["variant_15m"][half]))
        L.append(_row(f"  うち1h {half}", h2["by_interval"][half]["1h"]))
    L += ["", f"H2判定: {h2['verdict']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle23(load_config(), "results"),
                     ensure_ascii=False, indent=2))
