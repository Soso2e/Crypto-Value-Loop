"""Research cycle #3 (2026-12-11): volume-shock reversal + slow trend.

Motivation: cycle #2 (same day) adopted A's volume-persistence filter
(live-v3, no trades yet) and rejected C's trend filter on the
pre-registered trade-count rule; C's daily-loss halt auto-cleared on
2026-12-11 and C kept losing (live last 24h: B +38.03/17 closed,
C -132.70/0-for-6, A live-v3 0 trades). Re-testing cycle #2 hypotheses
would be data dredging, so this cycle tests the next two hypotheses
from docs/prior_research.md's ranking that the current data can judge:

Pre-registered hypotheses and rules (fixed before running):
  H1 (B, prior-research #4): conditioning mean-reversion entries on a
      volume shock (signal-bar volume >= 1.5x the mean of the previous
      `window` bars) concentrates the reversal edge enough to improve
      BOTH pooled test net PnL and expectancy per trade vs deployed B,
      keeping >= half the trades, with train-half expectancy also
      improving (direction consistency). All four required: cycle #2
      showed PnL can "improve" merely by trading less at unchanged
      expectancy, which is loss reduction, not edge.
  H2 (D prototype, prior-research #1): a slow long/flat trend rule on
      1h bars (cross above/below SMA(168) = one week, max hold 30 days,
      20% catastrophe stop, no take-profit) earns positive pooled test
      PnL with >= 10 trades and better expectancy than C on 1h only.
      Even if H2 passes it is NOT adopted live in this cycle: a new
      strategy is a major change needing the user's approval and a
      longer history (1h test half is only ~110 days). Passing only
      earns a proposal; failing retires the prototype for now.
  Descriptive companions (never selection criteria): fee-doubled
  variants (cost x2 sensitivity) and per-symbol buy-and-hold test
  returns for context.

Method: live default_params fixed, one factor changed at a time, gate
v2, 50/50 time split, test half evaluated (train half only for the H1
direction check). Caveat as in cycle #2: the test half overlaps the
live period and STEP 2 / cycle #1-2 usage; it is comparative evidence,
not pristine untouched data. Paper only; no order code exists here.
"""
from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest, split_series
from .config import db_path
from .strategies import MACross, MeanReversion, SlowTrend


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _load_series(conn, cfg, now_ms):
    series = {}
    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            candles = dbmod.load_candles(conn, symbol, interval, limit=10 ** 9)
            candles = [c for c in candles if c.close_time <= now_ms]
            if len(candles) >= 100:
                series[(symbol, interval)] = split_series(
                    candles, float(cfg.get("backtest", {}).get(
                        "train_fraction", 0.5)))
    return series


def _pooled(series, cfg, strategy, params, intervals=("15m", "1h"),
            half="test"):
    agg = {"net_pnl": 0.0, "trades": 0, "wins": 0, "fees": 0.0,
           "signals": 0, "rejections": 0, "per_series": {}}
    for (symbol, interval), (train, test, _idx) in sorted(series.items()):
        if interval not in intervals:
            continue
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
        agg["per_series"][f"{symbol}/{interval}"] = {
            "net_pnl": m["net_pnl"], "trades": m["trades"],
            "win_rate": round(m["win_rate"], 4)}
    agg["net_pnl"] = round(agg["net_pnl"], 2)
    agg["fees"] = round(agg["fees"], 2)
    agg["win_rate"] = round(agg["wins"] / agg["trades"], 4) if agg["trades"] else 0.0
    agg["expectancy"] = round(agg["net_pnl"] / agg["trades"], 2) if agg["trades"] else 0.0
    return agg


def run_cycle3(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = _load_series(conn, cfg, now_ms)
    b, c, d = MeanReversion(), MACross(), SlowTrend()

    fee2_cfg = copy.deepcopy(cfg)
    fee2_cfg["backtest"]["fee_rate"] = float(
        cfg.get("backtest", {}).get("fee_rate", 0.001)) * 2
    slow_cfg = copy.deepcopy(cfg)
    slow_cfg["backtest"]["max_hold_bars"] = dict(
        cfg.get("backtest", {}).get("max_hold_bars", {}), **{"1h": 24 * 30})
    slow_fee2_cfg = copy.deepcopy(slow_cfg)
    slow_fee2_cfg["backtest"]["fee_rate"] = fee2_cfg["backtest"]["fee_rate"]

    variants: dict[str, dict] = {}

    # --- H1: B volume-shock conditioning --------------------------------
    b_base = dict(b.default_params)
    b_shock = dict(b_base, volume_shock_ratio=1.5)
    variants["B_base"] = _pooled(series, cfg, b, b_base)
    variants["B_volshock1.5"] = _pooled(series, cfg, b, b_shock)
    variants["B_base_train"] = _pooled(series, cfg, b, b_base, half="train")
    variants["B_volshock1.5_train"] = _pooled(
        series, cfg, b, b_shock, half="train")
    variants["B_volshock1.5_fee2x"] = _pooled(series, fee2_cfg, b, b_shock)

    # --- H2: slow trend prototype (1h only) ------------------------------
    variants["D_slow168_1h"] = _pooled(
        series, slow_cfg, d, dict(d.default_params), intervals=("1h",))
    variants["D_slow168_1h_train"] = _pooled(
        series, slow_cfg, d, dict(d.default_params), intervals=("1h",),
        half="train")
    variants["D_slow168_1h_fee2x"] = _pooled(
        series, slow_fee2_cfg, d, dict(d.default_params), intervals=("1h",))
    variants["C_1h_only"] = _pooled(
        series, cfg, c, dict(c.default_params), intervals=("1h",))

    # Buy-and-hold context over the 1h test half (descriptive only).
    buy_hold = {}
    for (symbol, interval), (_train, test, _idx) in sorted(series.items()):
        if interval == "1h" and len(test) >= 2 and test[0].close:
            buy_hold[symbol] = round(test[-1].close / test[0].close - 1.0, 4)

    v, base = variants["B_volshock1.5"], variants["B_base"]
    vt, baset = variants["B_volshock1.5_train"], variants["B_base_train"]
    h1 = {
        "hypothesis": "B volume-shock conditioning (1.5x)",
        "pnl_delta": round(v["net_pnl"] - base["net_pnl"], 2),
        "expectancy_delta": round(v["expectancy"] - base["expectancy"], 2),
        "trade_ratio": round(v["trades"] / base["trades"], 3)
        if base["trades"] else None,
        "train_expectancy_delta": round(
            vt["expectancy"] - baset["expectancy"], 2),
        "adopt_candidate": bool(
            v["net_pnl"] > base["net_pnl"]
            and v["expectancy"] > base["expectancy"]
            and base["trades"] and v["trades"] >= 0.5 * base["trades"]
            and vt["expectancy"] > baset["expectancy"]),
    }
    dv, cv = variants["D_slow168_1h"], variants["C_1h_only"]
    h2 = {
        "hypothesis": "D slow trend SMA(168) on 1h (prototype, not live)",
        "test_net_pnl": dv["net_pnl"],
        "test_trades": dv["trades"],
        "expectancy_delta_vs_C_1h": round(
            dv["expectancy"] - cv["expectancy"], 2),
        "proposal_candidate": bool(
            dv["net_pnl"] > 0 and dv["trades"] >= 10
            and dv["expectancy"] > cv["expectancy"]),
        "live_adoption": "never in this cycle (new strategy = user approval)",
    }

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("live default_params fixed; one factor at a time; "
                   "gate v2; 50/50 split, test half evaluated; test half "
                   "overlaps live period and STEP 2 / cycle #1-2 usage "
                   "(not pristine)"),
        "adoption_rule_H1": ("test PnL and expectancy both improve, "
                             "trades >= half of baseline, train "
                             "expectancy also improves"),
        "proposal_rule_H2": ("test PnL > 0, >= 10 trades, expectancy "
                             "beats C 1h-only; proposal only, no live "
                             "adoption without user approval"),
        "variants": variants,
        "buy_and_hold_1h_test_return": buy_hold,
        "verdicts": [h1, h2],
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle3.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle3.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #3 検証結果（2026-12-11）", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}",
         f"H1判定基準（事前登録）: {report['adoption_rule_H1']}",
         f"H2判定基準（事前登録）: {report['proposal_rule_H2']}", "",
         "| 変種 | 純利益 | 取引 | 勝率 | 1取引あたり | シグナル | ゲート除外 | 手数料 |",
         "|---|---|---|---|---|---|---|---|"]
    for name, v in report["variants"].items():
        L.append(f"| {name} | {v['net_pnl']} | {v['trades']} | "
                 f"{v['win_rate']:.1%} | {v['expectancy']} | {v['signals']} | "
                 f"{v['rejections']} | {v['fees']} |")
    L += ["", "## 判定（事前登録基準）", ""]
    h1, h2 = report["verdicts"]
    L.append(f"- H1 {h1['hypothesis']}: 損益差 {h1['pnl_delta']:+.2f}、"
             f"期待値差 {h1['expectancy_delta']:+.2f}、取引数比 "
             f"{h1['trade_ratio']}、train期待値差 "
             f"{h1['train_expectancy_delta']:+.2f} → "
             f"{'採用候補' if h1['adopt_candidate'] else '採用しない'}")
    L.append(f"- H2 {h2['hypothesis']}: test純利益 {h2['test_net_pnl']}、"
             f"取引 {h2['test_trades']}、C(1h)比期待値差 "
             f"{h2['expectancy_delta_vs_C_1h']:+.2f} → "
             f"{'提案候補' if h2['proposal_candidate'] else '提案しない'}"
             f"（ライブ採用は本サイクルでは行わない）")
    bh = report["buy_and_hold_1h_test_return"]
    if bh:
        L += ["", "## 参考: 1h test半分のバイ・アンド・ホールド騰落率", "",
              ", ".join(f"{k} {v:+.1%}" for k, v in bh.items())]
    L += ["", "## 銘柄×時間軸（純利益 / 取引数）", ""]
    names = list(report["variants"])
    series_keys = sorted({k for v in report["variants"].values()
                          for k in v["per_series"]})
    L.append("| 系列 | " + " | ".join(names) + " |")
    L.append("|---|" + "---|" * len(names))
    for sk in series_keys:
        cells = []
        for name in names:
            cell = report["variants"][name]["per_series"].get(sk)
            cells.append(f"{cell['net_pnl']} / {cell['trades']}"
                         if cell else "-")
        L.append(f"| {sk} | " + " | ".join(cells) + " |")
    L += ["", "採否の最終判断は docs/research_cycle.md のサイクル #3 に記録する。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"
