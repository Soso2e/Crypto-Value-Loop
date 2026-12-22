"""Research cycle #20 (2026-12-22): E+F 50/50 portfolio combination.

Live observation (DB, 2026-12-22 13:01 UTC, trailing 24h, cycle 1213,
cvl-runner active): A live-v3 0 entries/exits, equity 9,908.89 (cum 22
trades, 6 wins, -91.11, all volume_drop_exit); B live-v2 10 entries /
12 exits (8 wins, +7.77; signal_exit 11/+40.07, stop_loss 1/-32.30),
1 open (XRP), equity 9,729.17 (cum 127, 72 wins, -270.83;
signal_exit +211.58 / stop_loss -509.72 / take_profit +27.32);
D live-d1 / E live-e2 flat, 10,000 each, 0 trades; F live-f2 18
settlements +0.3187 (down from +1.0860 prior 24h), cum 144 settlements
funding +7.9100 vs fees 10.0002, equity 9,997.91, 0 rebalances, no
liquidation warning. Halt: C manual stop only; reconcile_diff 0.0 all.
Audit 24h: candidates 19 (all B) / entries 10 / exits 12 / gate
rejections 9 (all B low_liquidity) / no_signal skips 2,485 /
collect_error 6 (Binance -1003 shared-IP ban, down from 12).

Why this question: E (multi-horizon trend, live-e2) and F (funding
carry, live-f2) are the only two strategies that passed pre-registered
criteria, yet they have only ever been evaluated standalone. Whether
combining them actually diversifies -- rather than merely diluting E --
has never been measured. A/B tweaks on the short live sample would be
data dredging (#15 PBO warning), D/E still have zero live trades, and
the conditional-carry variant was already tested in #10 (test worse
than always-on), so none of those are re-run.

HYPOTHESIS (ONE trial, fixed before running; trial ledger 22 -> 23):
a static 50/50 capital split between E_taper (live-e2 params) and
always-on F carry, no rebalancing (exactly the separate-account live
structure at half size each), beats the honest dilution baseline
"50% E + 50% cash" on risk-adjusted terms in BOTH halves. Beating
E-alone on drawdown is NOT evidence (halving exposure does that
trivially); the F sleeve must beat cash.

Method: common daily candles (6 symbols), evaluation capped at the
last day covered by the Binance funding archive (2026-11), 50/50
chronological split, 200-day warmup per segment (cycle #8 convention).
E sleeve: cycle #5/#8 engine (single 10,000 account, gate v2, fee
0.1%/side, slippage floor 5bp, next-open fills, 20% catastrophe stop,
DD taper 5%/x0.5 = live-e2). F sleeve: cycle #10 always-on model
(notional = capital/1.5/6 per symbol, entry+exit fee 0.15% of
notional each side, funding collected at each 8h settlement, marked
daily UTC). Curves: combo = 0.5*E + 0.5*F; dilution = 0.5*E + 5,000.
Caveats stated up front: F model ignores basis change, liquidation
and margin top-ups (#14/#16/#17 -- its drawdown is understated, so
combo drawdown is a lower bound); E/F were both designed/selected on
this same history (#15), so this prices combination, it is not
untouched data; no rebalancing variant is tried (one trial only).

PRE-REGISTERED CRITERIA (ALL required):
  1. test Sharpe (ann.) combo > dilution baseline
  2. test max DD combo <= dilution baseline
  3. train Sharpe (ann.) combo > dilution baseline
  4. test net PnL combo > dilution baseline (F sleeve beats cash)
  5. |daily-return correlation(E, F)| in test < 0.30 (mechanism)
Pass or fail, live allocation is UNCHANGED today: capital allocation
is the user's decision, and D/E/F forward records are still thin.
Pass only licenses a future allocation proposal with these numbers.
Paper only; no order code exists here.
"""
from __future__ import annotations

import json
import math
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .config import db_path
from .cycle10 import fetch_funding
from .cycle5 import _fmt_ms, run_portfolio
from .cycle8 import _segment
from .strategies import MultiHorizonTrend

WARMUP_DAYS = 200
CAPITAL = 10_000.0
DAY_MS = 86_400_000

CRITERIA = {
    "test_sharpe_beats_dilution":
        "test Sharpe combo > 50% E + 50% cash",
    "test_dd_not_worse_than_dilution":
        "test max DD combo <= 50% E + 50% cash",
    "train_sharpe_beats_dilution":
        "train Sharpe combo > 50% E + 50% cash",
    "test_net_beats_dilution":
        "test net PnL combo > 50% E + 50% cash",
    "test_correlation_below_030":
        "|corr(E, F) daily returns| in test < 0.30",
}


def daily_returns(curve: list[float]) -> list[float]:
    return [curve[i] / curve[i - 1] - 1.0
            for i in range(1, len(curve)) if curve[i - 1] > 0]


def curve_metrics(curve: list[float]) -> dict:
    if not curve:
        return {"net_pnl": 0.0, "final_equity": 0.0,
                "max_drawdown_pct": 0.0, "sharpe_ann": 0.0, "days": 0}
    peak = curve[0]
    max_dd = 0.0
    for v in curve:
        peak = max(peak, v)
        if peak > 0:
            max_dd = max(max_dd, (peak - v) / peak)
    rets = daily_returns(curve)
    sharpe = 0.0
    if len(rets) >= 2:
        sd = statistics.pstdev(rets)
        if sd > 0:
            sharpe = statistics.fmean(rets) / sd * math.sqrt(365.0)
    return {
        "net_pnl": round(curve[-1] - CAPITAL, 2),
        "final_equity": round(curve[-1], 2),
        "max_drawdown_pct": round(max_dd, 4),
        "sharpe_ann": round(sharpe, 4),
        "days": len(curve),
    }


def correlation(a: list[float], b: list[float]) -> float | None:
    n = min(len(a), len(b))
    if n < 2:
        return None
    a, b = a[:n], b[:n]
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((x - mb) ** 2 for x in b))
    if sa == 0 or sb == 0:
        return None
    return round(sum((x - ma) * (y - mb) for x, y in zip(a, b))
                 / (sa * sb), 4)


def carry_daily_curve(funding: dict[str, list[tuple[int, float]]],
                      day_starts_ms: list[int]) -> list[float]:
    """Always-on carry equity (capital 10,000) marked at each UTC day
    in ``day_starts_ms`` (day open times). Entry fee is charged before
    the first day, exit fee after the last settlement in range, so the
    final point is net of round-trip fees (cycle #10 model)."""
    if not day_starts_ms:
        return []
    symbols = list(funding)
    notional = CAPITAL / 1.5 / len(symbols)
    fee_side = 0.0015 * notional * len(symbols)
    start_ms = day_starts_ms[0]
    end_ms = day_starts_ms[-1] + DAY_MS
    # Funding PnL bucketed by UTC day index relative to first day.
    daily_pnl: dict[int, float] = {}
    for series in funding.values():
        for t, rate in series:
            if start_ms <= t < end_ms:
                idx = (t - start_ms) // DAY_MS
                daily_pnl[idx] = daily_pnl.get(idx, 0.0) + rate * notional
    curve = []
    equity = CAPITAL - fee_side
    for i in range(len(day_starts_ms)):
        equity += daily_pnl.get(i, 0.0)
        curve.append(equity)
    curve[-1] -= fee_side  # exit fees at segment end
    return curve


def combine(e_curve: list[float], f_curve: list[float]) -> dict:
    n = min(len(e_curve), len(f_curve))
    e, f = e_curve[:n], f_curve[:n]
    combo = [0.5 * x + 0.5 * y for x, y in zip(e, f)]
    dilution = [0.5 * x + 0.5 * CAPITAL for x in e]
    return {
        "E_alone": curve_metrics(e),
        "F_alone": curve_metrics(f),
        "combo_50_50": curve_metrics(combo),
        "dilution_E50_cash": curve_metrics(dilution),
        "corr_E_F_daily": correlation(daily_returns(e),
                                      daily_returns(f)),
    }


def run_cycle20(cfg: dict, out_dir: str | Path | None = None,
                cache_dir: str | Path = "data/funding_cache") -> dict:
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

    funding = {s: fetch_funding(s, Path(cache_dir)) for s in symbols}
    last_funding_ms = max(t for v in funding.values() for t, _ in v)
    end = sum(1 for t in common if t <= last_funding_ms)
    split = end // 2

    strat = MultiHorizonTrend()
    e_params = dict(strat.default_params, dd_taper_threshold=0.05,
                    dd_taper_factor=0.5)

    halves = {}
    for half, (start, seg_end) in (("train", (WARMUP_DAYS, split)),
                                   ("test", (split, end))):
        seg, warm = _segment(series, symbols, start, seg_end,
                             WARMUP_DAYS)
        v = run_portfolio(seg, symbols, cfg, strat=strat,
                          params=dict(e_params), warmup_days=warm,
                          include_equity_curve=True)
        e_curve = v.pop("equity_curve", [])
        f_curve = carry_daily_curve(funding, common[start:seg_end])
        halves[half] = {
            "from": _fmt_ms(common[start]),
            "to": _fmt_ms(common[seg_end - 1]),
            "days": seg_end - start,
            "E_trades": v["trades"],
            **combine(e_curve, f_curve),
        }

    tr, te = halves["train"], halves["test"]
    checks = {
        "test_sharpe_beats_dilution":
            te["combo_50_50"]["sharpe_ann"]
            > te["dilution_E50_cash"]["sharpe_ann"],
        "test_dd_not_worse_than_dilution":
            te["combo_50_50"]["max_drawdown_pct"]
            <= te["dilution_E50_cash"]["max_drawdown_pct"],
        "train_sharpe_beats_dilution":
            tr["combo_50_50"]["sharpe_ann"]
            > tr["dilution_E50_cash"]["sharpe_ann"],
        "test_net_beats_dilution":
            te["combo_50_50"]["net_pnl"]
            > te["dilution_E50_cash"]["net_pnl"],
        "test_correlation_below_030":
            te["corr_E_F_daily"] is not None
            and abs(te["corr_E_F_daily"]) < 0.30,
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "E_taper (live-e2) + F always-on carry, 50/50 static",
        "hypothesis": (
            "Static 50/50 E+F (no rebalancing) beats the dilution "
            "baseline 50% E + 50% cash on Sharpe in both halves, "
            "without worse test drawdown; |corr(E,F)| < 0.30 in test."),
        "data": {"common_days": len(common),
                 "eval_days_capped_by_funding_archive": end,
                 "from": _fmt_ms(common[0]) if common else None,
                 "split_at": _fmt_ms(common[split]),
                 "to": _fmt_ms(common[end - 1]),
                 "warmup_days": WARMUP_DAYS},
        "method": (
            "E: cycle #5/#8 engine, live-e2 params (DD taper 5%/x0.5), "
            "200d warmup per segment; F: cycle #10 always-on carry "
            "(notional capital/1.5/6, 0.15% fee per side), daily UTC "
            "marks; combo = 0.5E + 0.5F, dilution = 0.5E + 5,000 cash"),
        "halves": halves,
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "combination_beats_dilution": all(checks.values()),
        "trial_ledger": "22 -> 23",
        "caveat": (
            "F model ignores basis/liquidation/margin top-ups "
            "(#14/#16/#17): combo drawdown is a lower bound. E and F "
            "were designed/selected on this same history (#15 PBO "
            "0.76), so this is not untouched data. Live allocation "
            "unchanged regardless: allocation is the user's decision."),
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle20.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle20.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #20 検証結果（2026-12-22）: E+F 50/50合算",
         "", f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}", f"方法: {report['method']}", ""]
    for half in ("train", "test"):
        h = report["halves"][half]
        L += [f"## {half}（{h['from']} 〜 {h['to']}、{h['days']}日、"
              f"E取引{h['E_trades']}、corr(E,F)={h['corr_E_F_daily']}）",
              "", "| 構成 | 純利益 | 最大DD | Sharpe(年率) |",
              "|---|---|---|---|"]
        for name in ("E_alone", "F_alone", "combo_50_50",
                     "dilution_E50_cash"):
            m = h[name]
            L.append(f"| {name} | {m['net_pnl']} | "
                     f"{m['max_drawdown_pct']:.1%} | {m['sharpe_ann']} |")
        L.append("")
    L += ["## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        L.append(f"- {'✅' if report['criteria_checks'][key] else '❌'} "
                 f"{desc}")
    verdict = ("E+F合算は希釈ベースラインを上回る"
               "（ライブ配分は不変、提案材料のみ）"
               if report["combination_beats_dilution"] else
               "E+F合算の優位は確認できず（ライブ不変）")
    L += ["", f"**判定: {verdict}**", "",
          f"留保: {report['caveat']}",
          "採否の最終記録は docs/research_cycle.md のサイクル #20。",
          "本結果は過去データに対する仮想検証であり、将来の収益を"
          "保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    root = Path(cfg["_project_root"])
    rep = run_cycle20(cfg, out_dir=root / "results",
                      cache_dir=root / "data" / "funding_cache")
    print(json.dumps({k: rep[k] for k in
                      ("data", "halves", "criteria_checks",
                       "combination_beats_dilution")},
                     ensure_ascii=False, indent=2))
