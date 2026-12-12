"""Research cycle #6 (2026-12-13): strategy E, multi-horizon trend.

Motivation: user instruction "research properly and build the strongest
E model". "Strongest" cannot be promised; what can be done is pick the
candidate with the strongest evidence that this infrastructure can
actually validate, pre-register criteria, and only deploy if it passes.

Candidate selection (recorded before validation):
  * Funding-rate carry / delta-neutral (prior-research #3, BIS WP 1087,
    He et al. Sharpe 3.35) has the strongest literature support, but
    was REJECTED for this cycle on feasibility, measured 2026-12-13:
    fapi.binance.com returns "Service unavailable from a restricted
    location" from this VM, so live funding rates cannot be collected;
    data.binance.vision archives fundingRate only monthly (lagged),
    and the runner's ledger models single-leg long positions -- a
    spot-long + perp-short + margin + 8h funding-accrual book would
    need new accounting that cannot be validated live with lagged
    data. Backtesting it on archives alone and deploying blind would
    break this project's rule that live behaviour must be measurable.
  * ML meta-labelling (#6) needs the evaluation infrastructure (#2,
    DSR/PBO/walk-forward) that does not exist yet; building E on it
    now would be unmeasurable.
  * Volume-shock reversal (#4) was already rejected in cycle #3
    (expectancy worsened). Re-running variants on the same test data
    is data dredging.
  * CHOSEN: multi-horizon daily time-series trend (prior-research #1,
    CTREND-style aggregation) combined with the cycle #5 sizing fix.
    D (single 28d lookback, 40% vol target, 25% cap) measured a
    single-account test max DD of 39.1%, above its own 30% halt line.
    E aggregates 7/14/28-day votes (all inside Dobrynskaya's evidenced
    2-4 week momentum window) and sizes at a 30% vol target / 20%
    per-symbol cap. E is a NEW slot; A/B/D parameters are untouched.

Formulation is fixed in cvl/strategies.py MultiHorizonTrend and was
NOT tuned on any result: horizons and thresholds from the literature,
sizing from the portfolio-vol argument in the class docstring.

Method: identical engine to cycle #5 (single 10,000 USDT account,
common daily period 2020-08-11.., chronological 50/50 train/test,
each half cold-started, signal at close fills next open, gate v2,
fee 0.1%/side, slippage proxy floor 5bp, 20% catastrophe stop).
D base is re-run in the same engine as the comparator. One E
formulation = one trial; no variants are tried for selection.
Fee-x2 is a robustness check, not a selection variant.

PRE-REGISTERED ADOPTION CRITERIA (fixed before running; ALL required
to deploy E live as live-e1 with a fresh 10,000 USDT account):
  1. test net PnL > 0 after costs (single account)
  2. train net PnL > 0 (direction consistency across halves)
  3. test max drawdown <= 30% (compatible with a 30% DD halt line,
     the level the user set for D) AND >= 5pp below D base test DD
  4. test trades >= 30
  5. test net PnL > 0 with fees doubled
  6. test Calmar (net PnL % of initial / max DD) >= D base test Calmar
     (risk-adjusted return not worse than the incumbent trend model)
If any criterion fails, E is NOT deployed; the reason and the next
candidate are reported instead. Paper only; no order code exists here.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .config import db_path
from .cycle5 import _fmt_ms, run_portfolio
from .strategies import DailyTrendMomentum, MultiHorizonTrend

CRITERIA = {
    "test_pnl_positive": "test net PnL > 0 after costs (single 10,000 account)",
    "train_pnl_positive": "train net PnL > 0",
    "test_dd_within_halt_and_better": (
        "test max DD <= 30% and >= 5pp below D base test max DD"),
    "test_trades_ge_30": "test trades >= 30",
    "test_pnl_positive_fee_x2": "test net PnL > 0 with fees doubled",
    "test_calmar_ge_d_base": (
        "test Calmar (net PnL % / max DD) >= D base test Calmar"),
}


def _calmar(variant: dict, initial: float = 10000.0):
    dd = variant["max_drawdown_pct"]
    if not dd:
        return None
    return round((variant["net_pnl"] / initial) / dd, 4)


def run_cycle6(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    symbols = list(cfg["symbols"])
    by_symbol = {}
    for symbol in symbols:
        candles = dbmod.load_candles(conn, symbol, "1d", limit=10 ** 9)
        by_symbol[symbol] = {c.open_time: c for c in candles
                             if c.close_time <= now_ms}
    common = sorted(set.intersection(
        *[set(by_symbol[s]) for s in symbols])) if symbols else []
    series = {s: [by_symbol[s][t] for t in common] for s in symbols}
    split = int(len(common) * float(
        cfg.get("backtest", {}).get("train_fraction", 0.5)))
    halves = {
        "train": {s: series[s][:split] for s in symbols},
        "test": {s: series[s][split:] for s in symbols},
    }
    strat_d = DailyTrendMomentum()
    strat_e = MultiHorizonTrend()
    variants = {}
    for half in ("train", "test"):
        variants[f"D_base_{half}"] = run_portfolio(
            halves[half], symbols, cfg, strat=strat_d)
        variants[f"E_multi_{half}"] = run_portfolio(
            halves[half], symbols, cfg, strat=strat_e)
    variants["E_multi_test_fee_x2"] = run_portfolio(
        halves["test"], symbols, cfg, strat=strat_e, fee_multiplier=2.0)
    for v in variants.values():
        v["calmar"] = _calmar(v)

    e_t, e_tr = variants["E_multi_test"], variants["E_multi_train"]
    d_t = variants["D_base_test"]
    checks = {
        "test_pnl_positive": e_t["net_pnl"] > 0,
        "train_pnl_positive": e_tr["net_pnl"] > 0,
        "test_dd_within_halt_and_better": (
            e_t["max_drawdown_pct"] <= 0.30
            and d_t["max_drawdown_pct"] - e_t["max_drawdown_pct"] >= 0.05),
        "test_trades_ge_30": e_t["trades"] >= 30,
        "test_pnl_positive_fee_x2":
            variants["E_multi_test_fee_x2"]["net_pnl"] > 0,
        "test_calmar_ge_d_base": (
            e_t["calmar"] is not None and d_t["calmar"] is not None
            and e_t["calmar"] >= d_t["calmar"]),
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "E_multi_horizon_trend",
        "formulation": {
            "horizons_days": list(strat_e.default_params["horizons_days"]),
            "vote_threshold": strat_e.default_params["vote_threshold"],
            "entry_score": strat_e.default_params["entry_score"],
            "exit_score": strat_e.default_params["exit_score"],
            "target_ann_vol": strat_e.default_params["target_ann_vol"],
            "max_fraction": strat_e.default_params["max_fraction"],
            "vol_window": strat_e.default_params["vol_window"],
            "stop_loss_pct": strat_e.exit_cfg["stop_loss_pct"],
        },
        "candidate_selection": (
            "Funding carry rejected on measured feasibility (fapi "
            "geo-blocked from this VM; archive monthly/lagged; runner "
            "ledger is single-leg). ML meta-labelling needs evaluation "
            "infra that does not exist yet. Volume-shock reversal "
            "already rejected cycle #3. Chosen: multi-horizon daily "
            "trend (prior-research #1) + cycle #5 sizing fix."),
        "data": {"common_days": len(common),
                 "from": _fmt_ms(common[0]) if common else None,
                 "to": _fmt_ms(common[-1]) if common else None,
                 "split_at": _fmt_ms(common[split]) if split < len(common) else None},
        "method": ("daily bars, common period all 6 symbols, 50/50 "
                   "chronological split, SINGLE 10,000 USDT account "
                   "(live shape, cycle #5 engine), sequential symbol "
                   "order, sizing fraction of remaining cash, gate v2, "
                   "fee 0.1%/side, slippage proxy floor 5bp, signal at "
                   "close fills next open, 20% catastrophe stop"),
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "adopt_live": all(checks.values()),
        "trials": ("1 E formulation (literature-fixed horizons/thresholds, "
                   "sizing from portfolio-vol argument); D base re-run as "
                   "comparator; fee-x2 robustness only. No variants tried "
                   "for selection."),
        "variants": variants,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle6.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle6.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #6 検証結果: 戦略E 複数ホライズン日次トレンド（2026-12-13）",
         "", f"生成: {report['generated_at']}",
         f"方法: {report['method']}",
         f"データ: 共通期間 {report['data']['common_days']} 日 "
         f"({report['data']['from']} .. {report['data']['to']}, "
         f"分割点 {report['data']['split_at']})",
         f"定式化: {report['formulation']}",
         f"候補選定: {report['candidate_selection']}",
         f"試行数: {report['trials']}", "",
         "## 結果（単一口座10,000 USDT）", "",
         "| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | "
         "最大DD | Sharpe(年率) | Calmar | 最終残高 | 最大グロス | 平均グロス |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, v in report["variants"].items():
        L.append(
            f"| {name} | {v['period']} | {v['net_pnl']} | {v['trades']} | "
            f"{v['win_rate']:.1%} | {v['expectancy']} | {v['fees']} | "
            f"{v['max_drawdown_pct']:.1%} | {v['sharpe_ann']} | "
            f"{v['calmar']} | {v['final_balance']} | "
            f"{v['max_gross_pct']:.1%} | {v['mean_gross_pct']:.1%} |")
    for name, v in report["variants"].items():
        L += ["", f"### {name} 銘柄別 / 年別エクイティ変化", "",
              ", ".join(f"{s} {d['net_pnl']} ({d['trades']}戦)"
                        for s, d in v["per_symbol"].items()),
              ", ".join(f"{y}: {d:+.2f}"
                        for y, d in v["per_year_equity_change"].items()),
              f"シグナル {v['signals']} / ゲート除外 {v['rejections']} / "
              f"保有中央値 {v['median_hold_days']} 日 / "
              f"最大同時建玉 {v['max_concurrent']}"]
    L += ["", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        ok = report["criteria_checks"][key]
        L.append(f"- {'✅' if ok else '❌'} {desc}")
    L += ["", f"**判定: {'全基準通過 → E採用可 (live-e1)' if report['adopt_live'] else '基準未達 → Eは投入しない'}**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #6。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    out_dir = Path(cfg["_project_root"]) / "results"
    rep = run_cycle6(cfg, out_dir=out_dir)
    for name, v in rep["variants"].items():
        print(f"{name:22s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"Sharpe={v['sharpe_ann']} Calmar={v['calmar']} "
              f"final={v['final_balance']}")
    print("checks:", rep["criteria_checks"], "adopt_live:", rep["adopt_live"])
