"""Research cycle #4 (2026-12-11): strategy D daily trend validation.

User instruction: create a D slot and start from validation; analyse
why the existing strategies lost (docs/loss_analysis.md). C was
manually stopped by the user on 2026-12-11 (34 trades, 6 wins,
-270.60); this cycle does not touch C, A or B parameters.

Hypothesis (prior-research ranking #1, docs/prior_research.md §5):
a slow daily time-series trend rule — 28-day trailing return with a
+/-1% hysteresis band, long/flat, volatility-targeted sizing
(target 40% annualised, max 25% of balance per symbol), judged once
per daily close — earns positive net PnL after realistic costs
(fee 0.1%/side + slippage proxy with 5bp floor, gate v2), unlike
the 15m/1h strategies whose ~30bp/trade cost drag swamps their edge.
The cycle #3 hourly prototype is retired; this is the literature
horizon (2-4 weeks) formulation, fixed BEFORE seeing any result.

Data: Binance public daily klines backfilled 2026-12-11 (6 symbols;
BTC/ETH from 2017-08-17, 3,404 bars; SOL shortest from 2020-08-11,
2,314 bars). Per-symbol chronological 50/50 train/test split (test
periods therefore differ per symbol; reported explicitly). Each
symbol backtests on its own 10,000 USDT (existing pooled convention);
pooled figures sum the six. Signal at daily close fills at next
day's open. Max hold 365 days, 20% catastrophe stop, no take-profit.
The test half starts cold (28-bar warmup inside test), as in prior
cycles.

PRE-REGISTERED ADOPTION CRITERIA (fixed before running; ALL required
for live adoption as a new 10,000 USDT account):
  1. test pooled net PnL > 0 after costs
  2. test trades >= 30 (statistically meaningful count)
  3. train pooled net PnL > 0 (direction consistency across halves)
  4. worst per-symbol test max drawdown <= 30%
  5. breadth: at least 4 of 6 symbols have test net PnL >= 0
     (not one symbol's luck)
If any criterion fails, D is NOT adopted live and the reason is
recorded. No parameter search: the single literature configuration
above is trial #1. Descriptive companions (never selection criteria,
counted as extra trials): fee-doubled sensitivity, lookback 14/56
sign-stability check, per-symbol buy-and-hold test returns.
Paper only; no order code exists here.
"""
from __future__ import annotations

import copy
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest, split_series
from .config import db_path
from .strategies import DailyTrendMomentum

CRITERIA = {
    "test_net_pnl_positive": "test pooled net PnL > 0 after costs",
    "test_trades_min_30": "test trades >= 30",
    "train_net_pnl_positive": "train pooled net PnL > 0",
    "worst_symbol_test_dd_max_30pct": "worst per-symbol test max DD <= 30%",
    "breadth_4_of_6": ">= 4 of 6 symbols test net PnL >= 0",
}


def _fmt_ms(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d")


def _pooled(series, cfg, strategy, params, half):
    agg = {"net_pnl": 0.0, "trades": 0, "wins": 0, "fees": 0.0,
           "signals": 0, "rejections": 0, "per_symbol": {},
           "hold_days": [], "notionals": []}
    for symbol, (train, test, _idx) in sorted(series.items()):
        candles = test if half == "test" else train
        res = run_backtest(candles, strategy, params, cfg,
                           gate_version="v2")
        m = res["metrics"]
        agg["net_pnl"] += m["net_pnl"]
        agg["trades"] += m["trades"]
        agg["wins"] += m["wins"]
        agg["fees"] += m["total_fees"]
        agg["signals"] += res["signals"]
        agg["rejections"] += len(res["rejections"])
        agg["hold_days"].extend(t["bars_held"] for t in res["trades"])
        agg["notionals"].extend(t["notional"] for t in res["trades"])
        agg["per_symbol"][symbol] = {
            "net_pnl": m["net_pnl"], "trades": m["trades"],
            "win_rate": round(m["win_rate"], 4),
            "max_drawdown_pct": round(m["max_drawdown_pct"], 4),
            "final_balance": m["final_balance"],
            "period": f"{_fmt_ms(candles[0].open_time)}.."
                      f"{_fmt_ms(candles[-1].open_time)}",
            "candles": len(candles)}
    agg["net_pnl"] = round(agg["net_pnl"], 2)
    agg["fees"] = round(agg["fees"], 2)
    agg["win_rate"] = round(agg["wins"] / agg["trades"], 4) if agg["trades"] else 0.0
    agg["expectancy"] = round(agg["net_pnl"] / agg["trades"], 2) if agg["trades"] else 0.0
    agg["median_hold_days"] = (statistics.median(agg.pop("hold_days"))
                               if agg["hold_days"] else None)
    notionals = agg.pop("notionals")
    agg["avg_notional"] = round(statistics.mean(notionals), 2) if notionals else None
    agg["worst_symbol_dd_pct"] = round(max(
        (v["max_drawdown_pct"] for v in agg["per_symbol"].values()),
        default=0.0), 4)
    agg["symbols_nonnegative"] = sum(
        1 for v in agg["per_symbol"].values() if v["net_pnl"] >= 0)
    return agg


def run_cycle4(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = {}
    data_info = {}
    for symbol in cfg["symbols"]:
        candles = dbmod.load_candles(conn, symbol, "1d", limit=10 ** 9)
        candles = [c for c in candles if c.close_time <= now_ms]
        data_info[symbol] = {
            "daily_candles_closed": len(candles),
            "from": _fmt_ms(candles[0].open_time) if candles else None,
            "to": _fmt_ms(candles[-1].open_time) if candles else None}
        if len(candles) >= 200:
            series[symbol] = split_series(
                candles, float(cfg.get("backtest", {}).get(
                    "train_fraction", 0.5)))

    d = DailyTrendMomentum()
    params = dict(d.default_params)
    slow_cfg = copy.deepcopy(cfg)
    slow_cfg["backtest"]["max_hold_bars"] = dict(
        cfg.get("backtest", {}).get("max_hold_bars", {}), **{"1d": 365})
    fee2_cfg = copy.deepcopy(slow_cfg)
    fee2_cfg["backtest"]["fee_rate"] = float(
        cfg.get("backtest", {}).get("fee_rate", 0.001)) * 2

    variants = {
        "D_daily28_test": _pooled(series, slow_cfg, d, params, "test"),
        "D_daily28_train": _pooled(series, slow_cfg, d, params, "train"),
        # descriptive only, counted as extra trials, never selection
        "D_daily28_test_fee2x": _pooled(series, fee2_cfg, d, params, "test"),
        "D_daily14_test_descriptive": _pooled(
            series, slow_cfg, d, dict(params, lookback_days=14), "test"),
        "D_daily56_test_descriptive": _pooled(
            series, slow_cfg, d, dict(params, lookback_days=56), "test"),
    }
    buy_hold = {}
    for symbol, (_train, test, _idx) in sorted(series.items()):
        if len(test) >= 2 and test[0].close:
            buy_hold[symbol] = round(test[-1].close / test[0].close - 1.0, 4)

    test, train = variants["D_daily28_test"], variants["D_daily28_train"]
    checks = {
        "test_net_pnl_positive": test["net_pnl"] > 0,
        "test_trades_min_30": test["trades"] >= 30,
        "train_net_pnl_positive": train["net_pnl"] > 0,
        "worst_symbol_test_dd_max_30pct": test["worst_symbol_dd_pct"] <= 0.30,
        "breadth_4_of_6": test["symbols_nonnegative"] >= 4,
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": d.name, "params": params,
        "data": data_info,
        "method": ("daily bars; per-symbol 50/50 chronological split; "
                   "each symbol own 10,000 USDT; signal at close fills "
                   "next open; fee 0.1%/side; slippage proxy floor 5bp; "
                   "gate v2; max hold 365d; 20% catastrophe stop"),
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "adopt_live": all(checks.values()),
        "trials": ("1 primary configuration (lookback 28) + 3 descriptive "
                   "companions (fee2x, lookback 14, lookback 56); "
                   "descriptive variants are not selection candidates"),
        "variants": variants,
        "buy_and_hold_test_return": buy_hold,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle4.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle4.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #4 検証結果: 戦略D 日次トレンド（2026-12-11）", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}",
         f"パラメータ（文献由来・固定）: {json.dumps(report['params'])}",
         f"試行数: {report['trials']}", "",
         "## データ（日次足・確定足のみ）", ""]
    for symbol, info in report["data"].items():
        L.append(f"- {symbol}: {info['daily_candles_closed']} 本 "
                 f"({info['from']} .. {info['to']})")
    L += ["", "## 結果（6銘柄合算、各銘柄独立10,000 USDT）", "",
          "| 変種 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | "
          "保有中央値(日) | 平均想定元本 | 最悪銘柄DD | 非負銘柄 |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for name, v in report["variants"].items():
        L.append(f"| {name} | {v['net_pnl']} | {v['trades']} | "
                 f"{v['win_rate']:.1%} | {v['expectancy']} | {v['fees']} | "
                 f"{v['median_hold_days']} | {v['avg_notional']} | "
                 f"{v['worst_symbol_dd_pct']:.1%} | "
                 f"{v['symbols_nonnegative']}/6 |")
    L += ["", "## 銘柄別（主構成 test）", "",
          "| 銘柄 | test期間 | 純利益 | 取引 | 勝率 | 最大DD | 最終残高 |",
          "|---|---|---|---|---|---|---|"]
    for symbol, v in report["variants"]["D_daily28_test"]["per_symbol"].items():
        L.append(f"| {symbol} | {v['period']} | {v['net_pnl']} | "
                 f"{v['trades']} | {v['win_rate']:.1%} | "
                 f"{v['max_drawdown_pct']:.1%} | {v['final_balance']} |")
    bh = report["buy_and_hold_test_return"]
    L += ["", "## 参考: test期間バイ・アンド・ホールド騰落率", "",
          ", ".join(f"{k} {v:+.1%}" for k, v in bh.items()),
          "", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        ok = report["criteria_checks"][key]
        L.append(f"- {'✅' if ok else '❌'} {desc}")
    L += ["", f"**判定: {'全基準通過 → ライブ採用可' if report['adopt_live'] else '基準未達 → ライブ採用しない'}**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #4。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    out_dir = Path(cfg["_project_root"]) / "results"
    rep = run_cycle4(cfg, out_dir=out_dir)
    for name, v in rep["variants"].items():
        print(f"{name:32s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} exp={v['expectancy']:.2f} "
              f"worstDD={v['worst_symbol_dd_pct']:.1%} "
              f"nonneg={v['symbols_nonnegative']}/6")
    print("checks:", rep["criteria_checks"], "adopt_live:", rep["adopt_live"])
