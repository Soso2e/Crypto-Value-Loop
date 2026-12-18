"""Research cycle #15 (2026-12-18): PBO/CSCV for D/E config selection.

Live observation (DB, 2026-12-18 12:52 UTC, trailing 24h, cycle 899,
cvl-runner active): A live-v3 1 entry / 1 exit (0 wins, -16.87,
volume_drop_exit), equity 9,968.33 (cum 11 trades, 3 wins, -31.67);
B live-v2 7 entries / 6 exits (2 wins, -116.05: signal_exit 4/-16.52,
stop_loss 2/-99.53), 1 open (BTC), equity 9,711.61 (cum 99, 55 wins,
-281.69; signal_exit +168.41 vs stop_loss -477.42 -- known structure);
D live-d1 / E live-e2 flat, 10,000.00 each, 0 trades; F live-f1
18 settlements in 24h (+1.4261), cum 72 settlements funding +3.5236
vs entry fees 10.0002, equity 9,993.52, no liquidation warning.
Halt: C manual stop only; reconcile_diff 0.0 all strategies.
Audit 24h: candidates 24 (A 9 / B 15), entries 8, exits 7, gate
rejections 16 (all low_liquidity), no_signal skips 2,818,
collect_error 16 (Binance -1003 shared-IP ban). A/B tweaks on the
same short live sample would be data dredging; D/E have zero live
trades, so no forward A/B stop criterion can be set from live data
yet (#6 hand-off). Instead this cycle closes the last evaluation-
infrastructure item deferred since cycle #4/#9: PBO via CSCV
(Bailey, Borwein, Lopez de Prado & Zhu 2017).

HYPOTHESIS (ONE measurement trial, fixed before running; trial
ledger 18 -> 19): selecting among the six D/E configurations this
project has actually put through pre-registered tests is not mostly
overfitting -- the in-sample best configuration tends to stay above
the out-of-sample median. Configurations (no new parameter values;
exactly the variants already tested in cycles #4-#13):
  D_base               cycle #4, live-d1
  D_grosscap60         cycle #5, rejected
  E_base               cycle #6, live-e1
  E_sma200             cycle #8, rejected
  E_taper              cycle #9, live-e2 (DD>=5% -> size x0.5)
  E_taper_funding_block cycle #13, rejected (base = E_taper)

Method: each configuration runs ONCE over the full common daily
period (single 10,000 USDT account, 200-day signal warmup, gate v2,
fee 0.1%/side, slippage proxy floor 5bp, signal at close fills next
open, 20% catastrophe stop -- the cycle #8/#9/#13 engine) and its
daily equity returns form one row of the CSCV matrix. The return
series is cut into S=16 contiguous blocks; all C(16,8)=12,870
combinations of 8 blocks form the in-sample set (complement =
out-of-sample). Per split, configurations are ranked by Sharpe
(mean/std of daily returns) IS and OOS; PBO is the fraction of
splits where the IS-best ranks at or below the OOS median
(logit(omega) <= 0, omega = rank/(N+1), rank 1 = worst).
Caveats, stated up front: these configurations were themselves
designed/selected using this same history, so CSCV here prices
selection among them, it does not create untouched data; daily
returns include flat days (0) and path-dependent compounding from
the single full-period run; with N=6 configurations the OOS rank is
coarse (7 possible omega values).

PRE-REGISTERED CRITERIA (ALL required to call D/E config selection
"not mostly overfit"):
  1. PBO <= 0.30 (well below the 0.5 coin-flip level)
  2. median OOS annualised Sharpe of the IS-best > 0
  3. mean OOS rank percentile (omega) of the IS-best >= 0.60
Pass or fail, live A/B/D/E/F are unchanged today: this is
measurement, not a strategy change, and D/E still have zero live
trades. Fail means the backtest ranking among D/E configs must be
read as unproven and only forward data can set the D/E stop
criterion; pass means selection carries signal but DSR (#9, 0.83 at
ledger N=13) and the missing forward record still gate any claim.
No parameter is tuned. Paper only; no order code exists here.
"""
from __future__ import annotations

import itertools
import json
import math
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .config import db_path
from .cycle10 import fetch_funding
from .cycle13 import make_entry_blocked
from .cycle5 import _fmt_ms, run_portfolio
from .cycle6 import _calmar
from .cycle8 import _segment
from .strategies import DailyTrendMomentum, MultiHorizonTrend

WARMUP_DAYS = 200
BLOCKS = 16

CRITERIA = {
    "pbo_within_30pct": "PBO <= 0.30 (vs 0.5 coin-flip level)",
    "median_oos_sharpe_positive":
        "median OOS annualised Sharpe of IS-best > 0",
    "mean_oos_rank_percentile_60":
        "mean OOS rank percentile (omega) of IS-best >= 0.60",
}


def sharpe_from_sums(n: int, total: float, total_sq: float) -> float:
    """Per-period Sharpe from count / sum / sum-of-squares."""
    if n < 2:
        return 0.0
    mean = total / n
    var = total_sq / n - mean * mean
    if var <= 0:
        return 0.0
    return mean / math.sqrt(var)


def cscv(returns: dict[str, list[float]], blocks: int = BLOCKS) -> dict:
    """Combinatorially symmetric cross-validation over config returns.

    ``returns`` maps config name -> daily returns, all the same
    length. Returns PBO and IS-best OOS statistics."""
    names = list(returns)
    lengths = {len(returns[n]) for n in names}
    if len(lengths) != 1:
        raise ValueError("all return series must have equal length")
    t = lengths.pop()
    if blocks % 2 or blocks < 2 or t < blocks:
        raise ValueError("blocks must be even and <= series length")
    bounds = [(round(i * t / blocks), round((i + 1) * t / blocks))
              for i in range(blocks)]
    # Per config per block: (n, sum, sum_sq) for O(1) split Sharpe.
    stats = {name: [] for name in names}
    for name in names:
        r = returns[name]
        for a, b in bounds:
            seg = r[a:b]
            stats[name].append((len(seg), sum(seg),
                                sum(x * x for x in seg)))
    totals = {name: (sum(s[0] for s in stats[name]),
                     sum(s[1] for s in stats[name]),
                     sum(s[2] for s in stats[name])) for name in names}

    splits = 0
    overfit = 0
    omegas: list[float] = []
    oos_sharpes: list[float] = []
    degradations: list[float] = []
    best_counts = {name: 0 for name in names}
    half = blocks // 2
    for is_blocks in itertools.combinations(range(blocks), half):
        is_set = set(is_blocks)
        is_sharpe, oos_sharpe = {}, {}
        for name in names:
            n_is = sum(stats[name][i][0] for i in is_set)
            s_is = sum(stats[name][i][1] for i in is_set)
            q_is = sum(stats[name][i][2] for i in is_set)
            n_t, s_t, q_t = totals[name]
            is_sharpe[name] = sharpe_from_sums(n_is, s_is, q_is)
            oos_sharpe[name] = sharpe_from_sums(
                n_t - n_is, s_t - s_is, q_t - q_is)
        best = max(names, key=lambda nm: is_sharpe[nm])
        best_counts[best] += 1
        # OOS rank of IS-best, 1 = worst .. N = best (ties: mean rank).
        worse = sum(1 for nm in names if oos_sharpe[nm] < oos_sharpe[best])
        tied = sum(1 for nm in names
                   if nm != best and oos_sharpe[nm] == oos_sharpe[best])
        rank = worse + 1 + tied / 2
        omega = rank / (len(names) + 1)
        omegas.append(omega)
        if omega <= 0.5:
            overfit += 1
        oos_sharpes.append(oos_sharpe[best] * math.sqrt(365.0))
        degradations.append(
            (is_sharpe[best] - oos_sharpe[best]) * math.sqrt(365.0))
        splits += 1
    return {
        "configs": names,
        "days": t,
        "blocks": blocks,
        "splits": splits,
        "pbo": round(overfit / splits, 4) if splits else None,
        "mean_omega": round(statistics.fmean(omegas), 4),
        "median_oos_sharpe_ann": round(statistics.median(oos_sharpes), 4),
        "median_sharpe_degradation_ann": round(
            statistics.median(degradations), 4),
        "is_best_frequency": {
            name: round(best_counts[name] / splits, 4) for name in names},
    }


def run_cycle15(cfg: dict, out_dir: str | Path | None = None,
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
    n = len(common)

    funding = {s: fetch_funding(s, Path(cache_dir)) for s in symbols}
    blocked_fn = make_entry_blocked(funding)
    d_strat, e_strat = DailyTrendMomentum(), MultiHorizonTrend()
    e_base = dict(e_strat.default_params)
    e_taper = dict(e_base, dd_taper_threshold=0.05, dd_taper_factor=0.5)
    configs = [
        ("D_base", d_strat, dict(d_strat.default_params), {}),
        ("D_grosscap60", d_strat, dict(d_strat.default_params),
         {"gross_cap": 0.6}),
        ("E_base", e_strat, e_base, {}),
        ("E_sma200", e_strat, dict(e_base, long_trend_window=200), {}),
        ("E_taper", e_strat, e_taper, {}),
        ("E_taper_funding_block", e_strat, e_taper,
         {"entry_blocked": blocked_fn}),
    ]
    seg, warm = _segment(series, symbols, WARMUP_DAYS, n, WARMUP_DAYS)
    returns: dict[str, list[float]] = {}
    summaries = {}
    for name, strat, params, extra in configs:
        v = run_portfolio(seg, symbols, cfg, strat=strat,
                          params=dict(params), warmup_days=warm,
                          include_equity_curve=True, **extra)
        curve = v.pop("equity_curve", [])
        returns[name] = [(curve[i] / curve[i - 1] - 1.0)
                         for i in range(1, len(curve))
                         if curve[i - 1] > 0]
        v["calmar"] = _calmar(v)
        summaries[name] = v
    result = cscv(returns)
    checks = {
        "pbo_within_30pct": result["pbo"] <= 0.30,
        "median_oos_sharpe_positive":
            result["median_oos_sharpe_ann"] > 0,
        "mean_oos_rank_percentile_60": result["mean_omega"] >= 0.60,
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "D/E config selection (PBO/CSCV)",
        "hypothesis": (
            "Selecting among the six already-tested D/E configurations "
            "(cycles #4-#13) is not mostly overfitting: the IS-best "
            "stays above the OOS median (PBO <= 0.30)."),
        "data": {"common_days": n,
                 "from": _fmt_ms(common[0]) if common else None,
                 "to": _fmt_ms(common[-1]) if common else None,
                 "warmup_days": WARMUP_DAYS},
        "method": (
            "each config once over the full common daily period "
            "(single 10,000 USDT account, 200-day warmup, gate v2, "
            "fee 0.1%/side, slippage floor 5bp, next-open fills, 20% "
            "catastrophe stop); daily equity returns -> CSCV with "
            f"S={BLOCKS} contiguous blocks, all C({BLOCKS},"
            f"{BLOCKS // 2}) splits, Sharpe ranking"),
        "config_summaries": summaries,
        "cscv": result,
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "selection_not_mostly_overfit": all(checks.values()),
        "trial_ledger": "18 -> 19",
        "caveat": (
            "configs were designed/selected on this same history; "
            "CSCV prices selection among them, it is not untouched "
            "data. N=6 configs makes OOS rank coarse. D/E have zero "
            "live trades; forward data still decides."),
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle15.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle15.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    c = report["cscv"]
    L = ["# 研究サイクル #15 検証結果（2026-12-18）: D/E構成選択のPBO/CSCV",
         "", f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}", f"方法: {report['method']}", "",
         "| 構成 | 純利益 | 取引 | 最大DD | Sharpe(年率) | IS最良頻度 |",
         "|---|---|---|---|---|---|"]
    for name, v in report["config_summaries"].items():
        L.append(f"| {name} | {v['net_pnl']} | {v['trades']} | "
                 f"{v['max_drawdown_pct']:.1%} | {v['sharpe_ann']} | "
                 f"{c['is_best_frequency'][name]:.1%} |")
    L += ["", f"CSCV: S={c['blocks']}ブロック、{c['splits']}分割、"
          f"{c['days']}日分リターン",
          f"- **PBO = {c['pbo']:.3f}**（0.5=コイン投げ水準）",
          f"- IS最良のOOS順位パーセンタイル平均 omega = "
          f"{c['mean_omega']:.3f}",
          f"- IS最良のOOS Sharpe（年率）中央値 = "
          f"{c['median_oos_sharpe_ann']}",
          f"- Sharpe劣化（IS-OOS、年率）中央値 = "
          f"{c['median_sharpe_degradation_ann']}",
          "", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        L.append(f"- {'✅' if report['criteria_checks'][key] else '❌'} {desc}")
    verdict = ("構成選択は過学習主体とは言えない（ライブ不変）"
               if report["selection_not_mostly_overfit"] else
               "構成選択は過学習主体の疑いが強い（ライブ不変、"
               "D/Eの優劣は前方データで決める）")
    L += ["", f"**判定: {verdict}**", "",
          f"留保: {report['caveat']}",
          "採否の最終記録は docs/research_cycle.md のサイクル #15。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    root = Path(cfg["_project_root"])
    rep = run_cycle15(cfg, out_dir=root / "results",
                      cache_dir=root / "data" / "funding_cache")
    print(json.dumps({k: rep[k] for k in
                      ("cscv", "criteria_checks",
                       "selection_not_mostly_overfit")},
                     ensure_ascii=False, indent=2))
