"""STEP 3 research cycle #1: controlled comparisons on untouched test data.

Two pre-registered hypotheses (see docs/research_cycle.md):

H1 (risk-gate v2): timeframe-normalising the liquidity threshold removes
   the systematic exclusion of 15m series seen in STEP 2 (513 rejections,
   all low_liquidity) without materially worsening test PnL.
H2 (volume-drop exit, strategy A): the anecdote's "exit when volume drops
   >=60%" rule improves strategy A. Tested as an ablation: identical
   params, identical gate, exit rule ON vs OFF.

Method: parameters are tuned on the TRAIN half only (same tuner as
STEP 2), frozen, then each variant is evaluated once on the TEST half.
Variants differ in exactly one factor at a time (gate version / exit
rule). v1 result files (results/backtest_results.json) are NOT touched;
output goes to results/ablation_step3.{json,md}.
"""
from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest, split_series, tune_params
from .config import db_path
from .strategies import MomentumBreakout


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def run_ablation(cfg: dict, out_dir: str | Path) -> dict:
    conn = dbmod.connect(db_path(cfg))
    train_fraction = float(cfg.get("backtest", {}).get("train_fraction", 0.5))
    now_ms = int(time.time() * 1000)
    strat = MomentumBreakout()
    exit_off = dict(strat.exit_cfg, volume_drop_exit=False)
    variants = {
        "v1_gate_exit_on": {"gate_version": "v1", "exit_cfg_override": None},
        "v2_gate_exit_on": {"gate_version": "v2", "exit_cfg_override": None},
        "v1_gate_exit_off": {"gate_version": "v1", "exit_cfg_override": exit_off},
        "v2_gate_exit_off": {"gate_version": "v2", "exit_cfg_override": exit_off},
    }
    pooled: dict[str, dict] = {k: {"net_pnl": 0.0, "trades": 0, "wins": 0,
                                   "signals": 0, "rejections": 0,
                                   "rejections_15m": 0, "fees": 0.0}
                               for k in variants}
    per_series = []
    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            candles = dbmod.load_candles(conn, symbol, interval, limit=10 ** 9)
            candles = [c for c in candles if c.close_time <= now_ms]
            if len(candles) < 100:
                continue
            train, test, _ = split_series(candles, train_fraction)
            chosen, _trials = tune_params(train, strat, cfg)
            row = {"symbol": symbol, "interval": interval,
                   "chosen_params": chosen, "variants": {}}
            for vname, kw in variants.items():
                res = run_backtest(test, strat, chosen, cfg, **kw)
                m = res["metrics"]
                agg = pooled[vname]
                agg["net_pnl"] += m["net_pnl"]
                agg["trades"] += m["trades"]
                agg["wins"] += m["wins"]
                agg["signals"] += res["signals"]
                agg["rejections"] += len(res["rejections"])
                agg["fees"] += m["total_fees"]
                if interval == "15m":
                    agg["rejections_15m"] += len(res["rejections"])
                row["variants"][vname] = {
                    "net_pnl": m["net_pnl"], "trades": m["trades"],
                    "win_rate": m["win_rate"], "signals": res["signals"],
                    "rejections": len(res["rejections"])}
            per_series.append(row)
    for agg in pooled.values():
        agg["net_pnl"] = round(agg["net_pnl"], 2)
        agg["fees"] = round(agg["fees"], 2)
        agg["win_rate"] = (agg["wins"] / agg["trades"]) if agg["trades"] else 0.0

    report = {"generated_at": _fmt_ms(now_ms), "strategy": strat.name,
              "note": "STEP 3 ablation; STEP 2 v1 files untouched. "
                      "Params tuned on train only, frozen for test.",
              "pooled_test": pooled, "per_series": per_series}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ablation_step3.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "ablation_step3.md").write_text(render_markdown(report),
                                           encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    p = report["pooled_test"]
    L = ["# STEP 3 アブレーション結果（戦略A・test は未使用データ）", "",
         f"生成: {report['generated_at']} / 戦略: {report['strategy']}",
         "パラメータは train のみで調整し test で凍結。変種は1因子だけが異なる。", "",
         "| 変種 | test 純利益 | 取引 | 勝率 | シグナル | ゲート除外 | うち15m除外 | 手数料 |",
         "|---|---|---|---|---|---|---|---|"]
    for name, a in p.items():
        L.append(f"| {name} | {a['net_pnl']} | {a['trades']} | {a['win_rate']:.1%} | "
                 f"{a['signals']} | {a['rejections']} | {a['rejections_15m']} | {a['fees']:.2f} |")
    L += ["", "## 銘柄×時間軸（純利益 / 除外数）", "",
          "| 銘柄 | 時間軸 | v1+exit有 | v2+exit有 | v1+exit無 | v2+exit無 |",
          "|---|---|---|---|---|---|"]
    for s in report["per_series"]:
        v = s["variants"]
        def cell(k):
            return f"{v[k]['net_pnl']} / {v[k]['rejections']}"
        L.append(f"| {s['symbol']} | {s['interval']} | {cell('v1_gate_exit_on')} | "
                 f"{cell('v2_gate_exit_on')} | {cell('v1_gate_exit_off')} | "
                 f"{cell('v2_gate_exit_off')} |")
    L += ["", "採否の判断は docs/research_cycle.md のサイクル #1 に記録する。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。"]
    return "\n".join(L) + "\n"
