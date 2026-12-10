"""Research cycle #2 (2026-12-11): live-observation-driven hypotheses.

Motivation (live paper, ~4 days, version live-v2): A +3.70 / 23 trades
(one BTC 1h win +82.47 dominates; every A exit was volume_drop_exit),
B +75.04 / 19, C -241.75 / 32 (halted on the daily loss limit). STEP 2
already showed all three strategies lose on untouched test data, so a
few live days prove nothing; this cycle only asks whether specific,
pre-registered changes would have helped on the backtest test half.

Pre-registered hypotheses and adoption rule (fixed before running):
  H1 (A): adding a volume-persistence entry condition (previous bar's
      volume >= trailing mean, on top of the surge) improves test PnL.
      Descriptive companions: volume_drop_ratio sensitivity (0.25/0.55
      vs the deployed 0.4) and 1h-only / 15m-only aggregation.
  H2 (C): a trend filter (enter only while close > SMA(100)) improves
      test PnL. Descriptive companions: 15m-only / 1h-only aggregation.
  H3 (B): the deployed default parameters are not a fragile outlier —
      one-at-a-time neighbours (window / z_entry / rsi_oversold) keep
      the same sign of test PnL. Sensitivity check only; the best
      neighbour on test must NOT be selected (that would be tuning on
      test).
  Adoption rule: a change is a live candidate only if pooled test net
  PnL improves over the deployed baseline AND trade count stays at
  least half of baseline. Anything else is rejected for live use.

Method: parameters are the LIVE default_params (what is actually
deployed), not train-tuned, and are identical across variants except
the single factor under test. Gate v2 (the live gate). 50/50 time
split, evaluate the test half. Caveat: the test half overlaps the live
period and was already used in STEP 2 / cycle #1, so it is not pristine
untouched data any more — results are comparative evidence, not proof
of profitability.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest, split_series
from .config import db_path
from .strategies import MACross, MeanReversion, MomentumBreakout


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
            half="test", exit_cfg_override=None):
    """Aggregate one variant over all series (test half by default)."""
    agg = {"net_pnl": 0.0, "trades": 0, "wins": 0, "fees": 0.0,
           "signals": 0, "rejections": 0, "per_series": {}}
    for (symbol, interval), (train, test, _idx) in sorted(series.items()):
        if interval not in intervals:
            continue
        candles = test if half == "test" else train
        res = run_backtest(candles, strategy, params, cfg,
                           exit_cfg_override=exit_cfg_override,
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
    return agg


def run_cycle2(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = _load_series(conn, cfg, now_ms)
    a, b, c = MomentumBreakout(), MeanReversion(), MACross()

    variants: dict[str, dict] = {}

    # --- H1: strategy A -------------------------------------------------
    a_base = dict(a.default_params)
    variants["A_base"] = _pooled(series, cfg, a, a_base)
    variants["A_persistence"] = _pooled(
        series, cfg, a, dict(a_base, volume_persistence=1))
    variants["A_exit_ratio_0.25"] = _pooled(
        series, cfg, a, a_base,
        exit_cfg_override=dict(a.exit_cfg, volume_drop_ratio=0.25))
    variants["A_exit_ratio_0.55"] = _pooled(
        series, cfg, a, a_base,
        exit_cfg_override=dict(a.exit_cfg, volume_drop_ratio=0.55))
    variants["A_1h_only"] = _pooled(series, cfg, a, a_base, intervals=("1h",))
    variants["A_15m_only"] = _pooled(series, cfg, a, a_base, intervals=("15m",))

    # --- H2: strategy C -------------------------------------------------
    c_base = dict(c.default_params)
    variants["C_base"] = _pooled(series, cfg, c, c_base)
    variants["C_trend100"] = _pooled(
        series, cfg, c, dict(c_base, trend_window=100))
    variants["C_15m_only"] = _pooled(series, cfg, c, c_base, intervals=("15m",))
    variants["C_1h_only"] = _pooled(series, cfg, c, c_base, intervals=("1h",))

    # --- H3: strategy B sensitivity (one factor at a time) --------------
    b_base = dict(b.default_params)
    variants["B_base"] = _pooled(series, cfg, b, b_base)
    variants["B_base_train"] = _pooled(series, cfg, b, b_base, half="train")
    for key, values in (("window", (14, 30)),
                        ("z_entry", (1.5, 2.5)),
                        ("rsi_oversold", (25.0, 45.0))):
        for v in values:
            variants[f"B_{key}={v}"] = _pooled(
                series, cfg, b, dict(b_base, **{key: v}))

    def verdict(variant: str, baseline: str) -> dict:
        v, base = variants[variant], variants[baseline]
        improves = v["net_pnl"] > base["net_pnl"]
        keeps_trades = v["trades"] >= 0.5 * base["trades"]
        return {"variant": variant, "baseline": baseline,
                "pnl_delta": round(v["net_pnl"] - base["net_pnl"], 2),
                "trade_ratio": round(v["trades"] / base["trades"], 3)
                if base["trades"] else None,
                "adopt_candidate": bool(improves and keeps_trades)}

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("live default_params fixed across variants; gate v2; "
                   "50/50 split, test half evaluated; test half overlaps "
                   "the live period and STEP 2 usage (not pristine)"),
        "adoption_rule": ("adopt candidate only if pooled test net PnL "
                          "improves vs deployed baseline and trades >= "
                          "half of baseline"),
        "variants": variants,
        "verdicts": [verdict("A_persistence", "A_base"),
                     verdict("C_trend100", "C_base")],
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle2.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle2.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #2 検証結果（2026-12-11）", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}",
         f"判定基準（事前登録）: {report['adoption_rule']}", "",
         "| 変種 | test 純利益 | 取引 | 勝率 | シグナル | ゲート除外 | 手数料 |",
         "|---|---|---|---|---|---|---|"]
    for name, v in report["variants"].items():
        L.append(f"| {name} | {v['net_pnl']} | {v['trades']} | "
                 f"{v['win_rate']:.1%} | {v['signals']} | {v['rejections']} "
                 f"| {v['fees']} |")
    L += ["", "## 判定（事前登録基準）", ""]
    for vd in report["verdicts"]:
        L.append(f"- {vd['variant']} vs {vd['baseline']}: "
                 f"損益差 {vd['pnl_delta']:+.2f} USDT、"
                 f"取引数比 {vd['trade_ratio']} → "
                 f"{'採用候補' if vd['adopt_candidate'] else '採用しない'}")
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
    L += ["", "採否の最終判断は docs/research_cycle.md のサイクル #2 に記録する。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"
