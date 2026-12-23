"""Research cycle #21 (2026-12-23): A burst -- concurrent cap and
liquidity-gate counterfactual.

Live observation (DB, 2026-12-23 13:01 UTC, trailing 24h, cycle 1296,
cvl-runner active): A live-v3 suddenly traded 10 entries / 10 exits
(5 wins, +30.48, all volume_drop_exit), equity 9,939.38 (cum 32
trades, 11 wins, -60.62) after days of silence; audit shows 35 A
candidates of which 25 were rejected low_liquidity (gate v2) and
entries clustered (5 in one runner cycle). B live-v2 2 entries /
3 exits (2 wins, +4.06, all signal_exit), equity 9,733.23 (cum 130,
74 wins, -266.77; signal_exit +215.64 / stop_loss -509.72 /
take_profit +27.32). D live-d1 / E live-e2 flat 10,000, 0 trades.
F live-f2 18 settlements +1.3053 (recovered from +0.3187), cum 162
settlements funding +9.2153 vs fees 10.0002, equity 9,999.22,
0 rebalances, margin ratios 44.5-52.2%, no liquidation warning.
Halt: C manual stop only; reconcile_diff 0.0 all. Audit 24h:
candidates 38 (A35/B3) / entries 13 / exits 13 / gate rejections 25
(all A low_liquidity) / no_signal skips 2,884 / collect_error 1
(Binance -1003 shared-IP ban, down from 6).

Two hypotheses, fixed BEFORE running (trial ledger 23 -> 25):

H1 (concurrent cap): capping A at 3 concurrent open positions (half
the symbol count, same a-priori choice as cycle #12 for B; no other
cap value tried) reduces the correlated-cluster tail without making
expectancy worse. Applied as a chronological filter over the baseline
trade stream (cycle #12 method; per-trade PnL unchanged, first-order
overlay, not a single-account re-simulation).
  Criteria (ALL required, same level as #12):
    1. test net PnL improves vs baseline
    2. test expectancy per trade improves
    3. test trades >= 50% of baseline
    4. train expectancy per trade improves
  Pass -> implement in runner as A live-v4 (fresh account), cap via
  config. Fail -> live unchanged.

H2 (liquidity-gate counterfactual): the gate rejected 71% of today's
A candidates. Is it protecting A or discarding its edge? Variant:
min_avg_quote_volume = 0 (liquidity check off; volatility and
slippage-cap checks stay), everything else identical. Note the
slippage proxy is volume-linked, so illiquid fills are charged more
in-model, but real book depth is unmeasured -- a pass therefore only
licenses a proposal to the user, NOT a live change today (removing a
safety gate is not a small change).
  Criteria (ALL required, stricter than H1):
    1. test net PnL improves vs baseline
    2. test expectancy per trade improves
    3. train net PnL improves vs baseline
    4. train expectancy per trade improves

Baseline for both: A live-v3 params (default + volume_persistence=1),
gate v2, 50/50 chronological split per series (6 symbols x 15m/1h),
fee 0.1%/side + slippage proxy, next-bar-open fills (cycle #2/#12
convention). Caveats: intraday history is short (15m from 2026-10,
1h from 2026-05); the test half overlaps the live period and was used
in STEP 2 / cycles #1-#3. Comparative evidence, not proof.
Paper only; no order code.
"""
from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest
from .config import db_path
from .cycle12 import (_load_series, _summarise, apply_cap, max_concurrent,
                      worst_24h_loss)
from .strategies import MomentumBreakout

CAP = 3


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _run_half(series, cfg, strategy, params, half):
    trades, signals, rejections = [], 0, []
    for (symbol, interval), (train, test, _idx) in sorted(series.items()):
        candles = test if half == "test" else train
        res = run_backtest(candles, strategy, params, cfg,
                           gate_version="v2")
        trades.extend(res["trades"])
        signals += res["signals"]
        rejections.extend(res["rejections"])
    low_liq = sum(1 for r in rejections
                  if any("low_liquidity" in x for x in r["reasons"]))
    return trades, {"signals": signals, "rejections": len(rejections),
                    "low_liquidity_rejections": low_liq}


def liquidity_off_cfg(cfg: dict) -> dict:
    """Deep copy with only the liquidity threshold disabled."""
    out = copy.deepcopy(cfg)
    out.setdefault("risk", {})["min_avg_quote_volume"] = 0.0
    return out


def evaluate(baseline: dict, capped: dict, gate_off: dict) -> dict:
    """Pre-registered criteria; pure function of the summaries."""
    cap_checks = {
        "test_pnl_improves":
            capped["test"]["net_pnl"] > baseline["test"]["net_pnl"],
        "test_expectancy_improves":
            capped["test"]["expectancy"] > baseline["test"]["expectancy"],
        "test_trades_at_least_half":
            capped["test"]["trades"] >= 0.5 * baseline["test"]["trades"],
        "train_expectancy_improves":
            capped["train"]["expectancy"] > baseline["train"]["expectancy"],
    }
    gate_checks = {
        "test_pnl_improves":
            gate_off["test"]["net_pnl"] > baseline["test"]["net_pnl"],
        "test_expectancy_improves":
            gate_off["test"]["expectancy"] > baseline["test"]["expectancy"],
        "train_pnl_improves":
            gate_off["train"]["net_pnl"] > baseline["train"]["net_pnl"],
        "train_expectancy_improves":
            gate_off["train"]["expectancy"] > baseline["train"]["expectancy"],
    }
    return {
        "cap": {"checks": cap_checks, "adopt": all(cap_checks.values())},
        "liquidity_gate_off": {
            "checks": gate_checks,
            "passes": all(gate_checks.values()),
            "live_change_today": False,
            "note": ("pass only licenses a user proposal; removing a "
                     "safety gate is not a small change"),
        },
    }


def run_cycle21(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = _load_series(conn, cfg, now_ms)
    a = MomentumBreakout()
    params = dict(a.default_params, volume_persistence=1)

    base, base_meta, capped, gate_off, gate_meta = {}, {}, {}, {}, {}
    for half in ("train", "test"):
        trades, meta = _run_half(series, cfg, a, params, half)
        base[half], base_meta[half] = _summarise(trades), meta
        capped[half] = _summarise(apply_cap(trades, CAP))
        trades_off, meta_off = _run_half(
            series, liquidity_off_cfg(cfg), a, params, half)
        gate_off[half], gate_meta[half] = _summarise(trades_off), meta_off

    verdict = evaluate(base, capped, gate_off)
    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("A live-v3 params (volume_persistence=1) fixed; gate "
                   "v2; 50/50 split per series; fee 0.1%/side + "
                   "slippage proxy; next-bar-open fills; H1 cap=3 "
                   "chronological overlay on baseline stream; H2 "
                   "min_avg_quote_volume=0 re-run"),
        "cap": CAP,
        "baseline": base, "baseline_meta": base_meta,
        "capped": capped,
        "liquidity_gate_off": gate_off,
        "liquidity_gate_off_meta": gate_meta,
        "verdict": verdict,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle21.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle21.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #21 検証結果（2026-12-23）: "
         "A同時建玉上限と流動性ゲート反実仮想", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時建玉 | "
         "最悪24h実現損益 |",
         "|---|---|---|---|---|---|---|"]
    for half in ("train", "test"):
        L.append(_row(f"baseline {half}", report["baseline"][half]))
        L.append(_row(f"cap={report['cap']} {half}",
                      report["capped"][half]))
        L.append(_row(f"liquidity-off {half}",
                      report["liquidity_gate_off"][half]))
    L += ["",
          f"baseline signals/rejections: {report['baseline_meta']}",
          f"liquidity-off signals/rejections: "
          f"{report['liquidity_gate_off_meta']}",
          f"事前登録基準: {report['verdict']}", ""]
    return "\n".join(L)
