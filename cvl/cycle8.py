"""Research cycle #8 (2026-12-13): E + long-term regime filter.

Motivation: E (multi-horizon 7/14/28d vote trend, cycle #6) is the
best-evidenced live strategy, but it can still enter on a 2-4 week
bounce inside a long downtrend (bear-market rally): the vote looks
at most 28 days back, so a strong month inside a year-long decline
scores +2/+3. Cycle #7's decomposition showed the analogous effect
for B (worst expectancy in the up regime = entries at trend
reversals), and prior research records both that crypto momentum
reverses beyond ~1 month (Dobrynskaya 2023) and that long-horizon
trend filters are the standard regime gate in trend following.
A/B tweaks on the same short intraday test data were rejected as
data dredging (cycles #3/#7); D/E are where the evidence is.

Hypothesis (ONE trial, fixed before running): adding a long-term
regime filter to E entries only -- enter only when the daily close
is above its 200-day SMA; exits, sizing, thresholds unchanged --
reduces single-account max drawdown materially while retaining
most of the net PnL. 200 days is the conventional long-term trend
window, chosen from practice, not tuned on this data; no other
window is tried.

Method: cycle #5/#6 portfolio engine (single 10,000 USDT account,
common daily period all 6 symbols, chronological 50/50 train/test,
gate v2, fee 0.1%/side, slippage proxy floor 5bp, signal at close
fills next open, 20% catastrophe stop). Difference from cycle #6:
both base and filtered run with a 200-day signal warmup before each
segment (``warmup_days``), because live E has full history and a
cold-start 200-day blind period at each segment boundary would be
an artefact penalising only the filtered variant. Base numbers
therefore differ from cycle #6 (path-dependent compounding makes
the warmup effect material); the comparison is within-cycle,
base vs filtered on identical segments. Robustness
companion (part of the criteria, not a selection variant): the
post-warmup common period is cut into 6 sequential equal folds,
each cold-started at 10,000 with its own preceding 200-day warmup
(walk-forward-style blocks, prior-research #2 evaluation infra).

PRE-REGISTERED ADOPTION CRITERIA (fixed before running; ALL required
to adopt the filter live as live-e2, fresh 10,000 USDT account,
long_trend_window=200, DD halt stays 30%; E is currently flat with
zero trades, so no position is orphaned and live-e1's record stays
separate):
  1. test net PnL > 0 after costs
  2. test max DD at least 2pp below E base test max DD
     (the filter must materially cut drawdown, not just trade less)
  3. test net PnL retains >= 70% of base test net PnL
     (if base <= 0, filtered test net PnL must be >= base)
  4. test trades >= 30 and >= 50% of base test trades
  5. train net PnL > 0 and train max DD not worse than base by
     more than 1pp (direction consistency across halves)
  6. filtered max DD <= base max DD in at least 4 of 6 folds
     (not a single-split artefact)
If any criterion fails, the filter is NOT adopted and live E stays
live-e1 unchanged; no other window is tried on this data.
Paper only; no order code exists here.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .config import db_path
from .cycle5 import _fmt_ms, run_portfolio
from .cycle6 import _calmar
from .strategies import MultiHorizonTrend

LONG_TREND_WINDOW = 200
FOLDS = 6

CRITERIA = {
    "test_pnl_positive": "test net PnL > 0 after costs",
    "test_dd_improves_2pp": "test max DD >= 2pp below E base test max DD",
    "test_pnl_retained_70pct": (
        "test net PnL >= 70% of base (or >= base if base <= 0)"),
    "test_trades_kept": "test trades >= 30 and >= 50% of base test trades",
    "train_consistent": (
        "train net PnL > 0 and train max DD not worse than base by > 1pp"),
    "folds_dd_not_worse_4_of_6": (
        "filtered max DD <= base max DD in at least 4 of 6 sequential folds"),
}


def _segment(series, symbols, start, end, warmup):
    """Series slice [start-warmup, end) with trading from `start`."""
    lo = max(0, start - warmup)
    return ({s: series[s][lo:end] for s in symbols}, start - lo)


def run_cycle8(cfg: dict, out_dir: str | Path | None = None) -> dict:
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
    n = len(common)
    split = int(n * float(cfg.get("backtest", {}).get(
        "train_fraction", 0.5)))

    strat = MultiHorizonTrend()
    base_params = dict(strat.default_params)
    filt_params = dict(base_params, long_trend_window=LONG_TREND_WINDOW)

    def run(start, end, params):
        seg, warm = _segment(series, symbols, start, end,
                             LONG_TREND_WINDOW)
        v = run_portfolio(seg, symbols, cfg, strat=strat, params=params,
                          warmup_days=warm)
        v["calmar"] = _calmar(v)
        return v

    variants = {}
    for half, (start, end) in (("train", (LONG_TREND_WINDOW, split)),
                               ("test", (split, n))):
        variants[f"E_base_{half}"] = run(start, end, base_params)
        variants[f"E_sma200_{half}"] = run(start, end, filt_params)

    # 6 sequential equal folds over the post-warmup period.
    fold_start = LONG_TREND_WINDOW
    fold_len = (n - fold_start) // FOLDS
    folds = []
    for k in range(FOLDS):
        start = fold_start + k * fold_len
        end = n if k == FOLDS - 1 else start + fold_len
        folds.append({
            "fold": k + 1,
            "base": run(start, end, base_params),
            "filtered": run(start, end, filt_params),
        })
    folds_dd_ok = sum(
        1 for f in folds
        if f["filtered"]["max_drawdown_pct"] <= f["base"]["max_drawdown_pct"])
    folds_pnl_ok = sum(
        1 for f in folds
        if f["filtered"]["net_pnl"] >= f["base"]["net_pnl"])

    b_t, f_t = variants["E_base_test"], variants["E_sma200_test"]
    b_tr, f_tr = variants["E_base_train"], variants["E_sma200_train"]
    checks = {
        "test_pnl_positive": f_t["net_pnl"] > 0,
        "test_dd_improves_2pp": (
            b_t["max_drawdown_pct"] - f_t["max_drawdown_pct"] >= 0.02),
        "test_pnl_retained_70pct": (
            f_t["net_pnl"] >= 0.70 * b_t["net_pnl"]
            if b_t["net_pnl"] > 0 else f_t["net_pnl"] >= b_t["net_pnl"]),
        "test_trades_kept": (
            f_t["trades"] >= 30 and f_t["trades"] >= 0.5 * b_t["trades"]),
        "train_consistent": (
            f_tr["net_pnl"] > 0
            and f_tr["max_drawdown_pct"] <= b_tr["max_drawdown_pct"] + 0.01),
        "folds_dd_not_worse_4_of_6": folds_dd_ok >= 4,
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "E_multi_horizon_trend",
        "hypothesis": (
            "E entries additionally require daily close > SMA(200d); "
            "exits/sizing/thresholds unchanged. One window (200d, "
            "conventional long-term trend), one trial."),
        "data": {"common_days": n,
                 "from": _fmt_ms(common[0]) if common else None,
                 "to": _fmt_ms(common[-1]) if common else None,
                 "split_at": _fmt_ms(common[split]) if split < n else None,
                 "warmup_days": LONG_TREND_WINDOW,
                 "folds": FOLDS, "fold_days": fold_len},
        "method": ("daily bars, common period all 6 symbols, 50/50 "
                   "chronological split, SINGLE 10,000 USDT account "
                   "(live shape, cycle #5 engine), 200-day signal "
                   "warmup before each segment for BOTH variants "
                   "(live has full history; base therefore differs "
                   "from cycle #6), gate v2, fee 0.1%/side, slippage "
                   "proxy floor 5bp, signal at close fills next open, "
                   "20% catastrophe stop; 6 sequential equal folds "
                   "after the initial warmup, each cold 10,000 with "
                   "preceding 200-day warmup"),
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "adopt_filter_live": all(checks.values()),
        "folds_dd_not_worse": folds_dd_ok,
        "folds_pnl_not_worse": folds_pnl_ok,
        "trials": ("1 hypothesis, 1 window (200d fixed before running); "
                   "folds are a robustness criterion, not a variant"),
        "variants": variants,
        "folds": folds,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle8.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle8.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def _row(name, v):
    return (f"| {name} | {v['period']} | {v['net_pnl']} | {v['trades']} | "
            f"{v['win_rate']:.1%} | {v['expectancy']} | {v['fees']} | "
            f"{v['max_drawdown_pct']:.1%} | {v['sharpe_ann']} | "
            f"{v['calmar']} | {v['final_balance']} | "
            f"{v['max_gross_pct']:.1%} | {v['mean_gross_pct']:.1%} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #8 検証結果: 戦略E + 200日SMA長期レジームフィルター（2026-12-13）",
         "", f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}",
         f"方法: {report['method']}",
         f"データ: 共通期間 {report['data']['common_days']} 日 "
         f"({report['data']['from']} .. {report['data']['to']}, "
         f"分割点 {report['data']['split_at']}, "
         f"warmup {report['data']['warmup_days']} 日, "
         f"フォールド {report['data']['folds']} × 約"
         f"{report['data']['fold_days']} 日)",
         f"試行数: {report['trials']}", "",
         "## 結果（単一口座10,000 USDT）", "",
         "| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | "
         "最大DD | Sharpe(年率) | Calmar | 最終残高 | 最大グロス | 平均グロス |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, v in report["variants"].items():
        L.append(_row(name, v))
    for name, v in report["variants"].items():
        L += ["", f"### {name} 銘柄別 / 年別エクイティ変化", "",
              ", ".join(f"{s} {d['net_pnl']} ({d['trades']}戦)"
                        for s, d in v["per_symbol"].items()),
              ", ".join(f"{y}: {d:+.2f}"
                        for y, d in v["per_year_equity_change"].items()),
              f"シグナル {v['signals']} / ゲート除外 {v['rejections']} / "
              f"保有中央値 {v['median_hold_days']} 日 / "
              f"最大同時建玉 {v['max_concurrent']}"]
    L += ["", "## 6分割フォールド（各cold 10,000、warmup 200日）", "",
          "| フォールド | 期間 | base純利益 | base最大DD | "
          "フィルター純利益 | フィルター最大DD | base取引 | フィルター取引 |",
          "|---|---|---|---|---|---|---|---|"]
    for f in report["folds"]:
        b, x = f["base"], f["filtered"]
        L.append(f"| {f['fold']} | {b['period']} | {b['net_pnl']} | "
                 f"{b['max_drawdown_pct']:.1%} | {x['net_pnl']} | "
                 f"{x['max_drawdown_pct']:.1%} | {b['trades']} | "
                 f"{x['trades']} |")
    L += ["", f"DDが悪化しなかったフォールド: "
          f"{report['folds_dd_not_worse']}/6、"
          f"純利益が悪化しなかったフォールド: "
          f"{report['folds_pnl_not_worse']}/6（記述）",
          "", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        ok = report["criteria_checks"][key]
        L.append(f"- {'✅' if ok else '❌'} {desc}")
    L += ["", f"**判定: {'全基準通過 → フィルター採用可 (live-e2)' if report['adopt_filter_live'] else '基準未達 → フィルター採用しない (live-e1不変)'}**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #8。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    out_dir = Path(cfg["_project_root"]) / "results"
    rep = run_cycle8(cfg, out_dir=out_dir)
    for name, v in rep["variants"].items():
        print(f"{name:16s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"Sharpe={v['sharpe_ann']} Calmar={v['calmar']} "
              f"final={v['final_balance']}")
    for f in rep["folds"]:
        b, x = f["base"], f["filtered"]
        print(f"fold{f['fold']} {b['period']} base pnl={b['net_pnl']:10.2f} "
              f"DD={b['max_drawdown_pct']:.1%} | filt pnl={x['net_pnl']:10.2f} "
              f"DD={x['max_drawdown_pct']:.1%}")
    print("checks:", rep["criteria_checks"],
          "adopt_filter_live:", rep["adopt_filter_live"])
