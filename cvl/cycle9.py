"""Research cycle #9 (2026-12-14): E drawdown-taper sizing + trial
ledger / deflated Sharpe for E.

Live observation motivating this cycle (DB, 2026-12-14 13:02 UTC,
trailing 24h): A live-v3 1 entry / 1 exit (0 wins, -10.61,
volume_drop_exit), equity 9,978.06; B live-v2 10 entries / 9 exits
(5 wins, -6.37, all signal_exit), 5 open, equity 10,060.95;
D live-d1 / E live-e1 flat, 0 trades, equity 10,000.00 each.
No halt except C's manual stop; reconcile_diff 0.0 everywhere;
collect errors 0; runner active at cycle 603. A/B intraday tweaks
remain data dredging on the same short test data (cycles #3/#7), so
the one strategy hypothesis again targets E, where the evidence is.

HYPOTHESIS 1 (ONE trial, fixed before running): drawdown-taper
sizing for E -- while account equity is >= 5% below its running
peak, new-entry notional is halved (x0.5); signals, exits and vol
targeting unchanged -- reduces single-account max drawdown
materially while retaining most of the net PnL. The rule is taken
verbatim from docs/prior_research.md ranking #8 ("DD5%で半減",
portfolio-level risk aggregation: the six symbols are effectively
one beta, Smales 2021; fractional-Kelly / DD-taper practice). It was
written down on 2026-12-11, before any of these results existed; no
other threshold or factor is tried. Unlike the cycle #8 SMA200
filter (which delays entries and can miss recoveries), the taper
never blocks an entry -- it only shrinks size while the account is
already losing, which is the state where the 30% DD halt is at risk.

Method: cycle #8 setup exactly (single 10,000 USDT account, common
daily period, chronological 50/50 train/test, 200-day signal warmup
before each segment for BOTH variants, gate v2, fee 0.1%/side,
slippage proxy floor 5bp, signal at close fills next open, 20%
catastrophe stop) plus the same 6 sequential folds as a robustness
criterion. Peak equity starts at the initial balance and updates on
daily mark-to-market equity, mirroring the live runner's
peak_balance. The test half has been used by cycles #4-#8 and is
not untouched data; that is exactly why component 2 exists.

PRE-REGISTERED ADOPTION CRITERIA (fixed before running; ALL required
to adopt the taper live as live-e2, fresh 10,000 USDT account,
dd_taper_threshold=0.05, dd_taper_factor=0.5, DD halt stays 30%;
E is flat with zero trades, so no position is orphaned and
live-e1's record stays separate):
  1. test net PnL > 0 after costs
  2. test max DD at least 2pp below E base test max DD
  3. test net PnL retains >= 70% of base test net PnL
     (if base <= 0, tapered test net PnL must be >= base)
  4. test trades >= 30 and >= 50% of base test trades
  5. train net PnL > 0 and train max DD not worse than base by
     more than 1pp
  6. tapered max DD <= base max DD in at least 4 of 6 folds
If any criterion fails, the taper is NOT adopted and live E stays
live-e1 unchanged; no other threshold/factor is tried on this data.

COMPONENT 2 (evaluation infrastructure, prior-research #2, deferred
since cycle #4): a trial ledger for cycles #1-#9 and a deflated
Sharpe ratio (Bailey & Lopez de Prado 2014) for E's test-half daily
returns. This is measurement, not a selection variant: it does not
gate today's adoption decision (the criteria above do), it prices
how much of E's apparent Sharpe could be selection across the
trials this project has actually run. The ledger below counts one
trial per pre-registered hypothesis; it is a LOWER bound on the
true trial count (STEP 2 grid searches and informal looks are not
fully reconstructible), so DSR is also reported at N=50 and N=100
as sensitivity. Var(SR_hat) under the null is taken as 1/T (iid
normal benchmark); skew/kurtosis of the actual daily returns enter
through the PSR denominator. Paper only; no order code exists here.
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
from .cycle5 import _fmt_ms, run_portfolio
from .cycle6 import _calmar
from .cycle8 import _segment
from .strategies import MultiHorizonTrend

DD_TAPER_THRESHOLD = 0.05
DD_TAPER_FACTOR = 0.5
WARMUP_DAYS = 200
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
        "tapered max DD <= base max DD in at least 4 of 6 sequential folds"),
}

# Trial ledger: one entry per pre-registered hypothesis this project
# has run (docs/research_cycle.md). Lower bound -- STEP 2 parameter
# grids are counted once here although they searched many combos.
TRIAL_LEDGER = [
    {"cycle": 1, "hypothesis": "A volume-drop exit ablation (keep/drop)",
     "verdict": "kept"},
    {"cycle": 1, "hypothesis": "risk gate v2 liquidity normalisation",
     "verdict": "adopted as measurement fix"},
    {"cycle": 2, "hypothesis": "A volume-persistence entry filter",
     "verdict": "adopted live-v3"},
    {"cycle": 2, "hypothesis": "C SMA100 trend filter",
     "verdict": "rejected (trade-count criterion)"},
    {"cycle": 2, "hypothesis": "B parameter sensitivity neighbourhood",
     "verdict": "no change"},
    {"cycle": 3, "hypothesis": "B volume-shock conditioning",
     "verdict": "rejected"},
    {"cycle": 3, "hypothesis": "slow trend prototype (1h SMA168)",
     "verdict": "rejected, formulation retired"},
    {"cycle": 4, "hypothesis": "D daily 28d trend, vol-targeted",
     "verdict": "adopted live-d1"},
    {"cycle": 5, "hypothesis": "D gross-exposure cap 60%",
     "verdict": "rejected"},
    {"cycle": 6, "hypothesis": "E multi-horizon 7/14/28d vote trend",
     "verdict": "adopted live-e1"},
    {"cycle": 7, "hypothesis": "B regime decomposition (conditional filter)",
     "verdict": "no concentration, no filter"},
    {"cycle": 8, "hypothesis": "E + SMA200 long-term regime filter",
     "verdict": "rejected"},
    {"cycle": 9, "hypothesis": "E drawdown taper (DD>=5% -> size x0.5)",
     "verdict": "this cycle"},
]

_EULER_GAMMA = 0.5772156649015329
_NORM = statistics.NormalDist()


def probabilistic_sharpe(sr: float, sr_benchmark: float, n_obs: int,
                         skew: float, kurtosis: float) -> float:
    """PSR: P(true Sharpe > benchmark) given estimated per-period SR.

    Bailey & Lopez de Prado (2012). ``kurtosis`` is non-excess
    (normal = 3). All Sharpes are per-period (here: daily).
    """
    if n_obs < 2:
        return 0.5
    denom_sq = 1.0 - skew * sr + ((kurtosis - 1.0) / 4.0) * sr * sr
    if denom_sq <= 0:
        return 0.5
    z = (sr - sr_benchmark) * math.sqrt(n_obs - 1) / math.sqrt(denom_sq)
    return _NORM.cdf(z)


def expected_max_sharpe_null(n_trials: int, n_obs: int) -> float:
    """E[max estimated Sharpe] across N zero-skill trials.

    Bailey & Lopez de Prado (2014) approximation with
    Var(SR_hat) = 1/T under the null (iid normal benchmark):
    SR0 = [(1-gamma) Phi^-1(1-1/N) + gamma Phi^-1(1-1/(N e))] / sqrt(T).
    """
    if n_trials <= 1 or n_obs < 1:
        return 0.0
    term = ((1.0 - _EULER_GAMMA) * _NORM.inv_cdf(1.0 - 1.0 / n_trials)
            + _EULER_GAMMA * _NORM.inv_cdf(1.0 - 1.0 / (n_trials * math.e)))
    return term / math.sqrt(n_obs)


def deflated_sharpe(daily_returns: list[float], n_trials: int) -> dict:
    """DSR of a daily return series after ``n_trials`` selections."""
    rets = [r for r in daily_returns if r == r]  # drop NaN defensively
    n = len(rets)
    if n < 2:
        return {"n_obs": n, "n_trials": n_trials, "dsr": None}
    mean = statistics.mean(rets)
    sd = statistics.pstdev(rets)
    if sd <= 0:
        return {"n_obs": n, "n_trials": n_trials, "dsr": None}
    sr_daily = mean / sd
    skew = statistics.mean([((r - mean) / sd) ** 3 for r in rets])
    kurt = statistics.mean([((r - mean) / sd) ** 4 for r in rets])
    sr0 = expected_max_sharpe_null(n_trials, n)
    return {
        "n_obs": n,
        "n_trials": n_trials,
        "sharpe_daily": round(sr_daily, 6),
        "sharpe_ann": round(sr_daily * math.sqrt(365.0), 4),
        "skew": round(skew, 4),
        "kurtosis": round(kurt, 4),
        "expected_max_sharpe_null_daily": round(sr0, 6),
        "expected_max_sharpe_null_ann": round(sr0 * math.sqrt(365.0), 4),
        "psr_vs_zero": round(
            probabilistic_sharpe(sr_daily, 0.0, n, skew, kurt), 4),
        "dsr": round(
            probabilistic_sharpe(sr_daily, sr0, n, skew, kurt), 4),
    }


def run_cycle9(cfg: dict, out_dir: str | Path | None = None) -> dict:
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
    taper_params = dict(base_params,
                        dd_taper_threshold=DD_TAPER_THRESHOLD,
                        dd_taper_factor=DD_TAPER_FACTOR)

    def run(start, end, params, include_curve=False):
        seg, warm = _segment(series, symbols, start, end, WARMUP_DAYS)
        v = run_portfolio(seg, symbols, cfg, strat=strat, params=params,
                          warmup_days=warm,
                          include_equity_curve=include_curve)
        v["calmar"] = _calmar(v)
        return v

    variants = {}
    for half, (start, end) in (("train", (WARMUP_DAYS, split)),
                               ("test", (split, n))):
        variants[f"E_base_{half}"] = run(
            start, end, base_params, include_curve=(half == "test"))
        variants[f"E_taper_{half}"] = run(start, end, taper_params)

    # DSR input: E base test-half daily equity returns. The curve is
    # popped so the stored report stays small.
    base_test_curve = variants["E_base_test"].pop("equity_curve", [])
    daily_rets = [(base_test_curve[i] / base_test_curve[i - 1] - 1.0)
                  for i in range(1, len(base_test_curve))
                  if base_test_curve[i - 1] > 0]
    ledger_n = len(TRIAL_LEDGER)
    dsr_block = {
        "series": "E base, test half, daily equity returns (flat days = 0)",
        "trial_ledger": TRIAL_LEDGER,
        "ledger_trial_count_lower_bound": ledger_n,
        "at_ledger_n": deflated_sharpe(daily_rets, ledger_n),
        "sensitivity_n50": deflated_sharpe(daily_rets, 50),
        "sensitivity_n100": deflated_sharpe(daily_rets, 100),
        "caveat": ("ledger counts one trial per pre-registered "
                   "hypothesis and is a lower bound (STEP 2 grids "
                   "searched many combos; the test half itself has "
                   "been reused by cycles #4-#9), so the N=50/100 "
                   "sensitivities are the honest range to read"),
    }

    fold_start = WARMUP_DAYS
    fold_len = (n - fold_start) // FOLDS
    folds = []
    for k in range(FOLDS):
        start = fold_start + k * fold_len
        end = n if k == FOLDS - 1 else start + fold_len
        folds.append({
            "fold": k + 1,
            "base": run(start, end, base_params),
            "tapered": run(start, end, taper_params),
        })
    folds_dd_ok = sum(
        1 for f in folds
        if f["tapered"]["max_drawdown_pct"] <= f["base"]["max_drawdown_pct"])
    folds_pnl_ok = sum(
        1 for f in folds
        if f["tapered"]["net_pnl"] >= f["base"]["net_pnl"])

    b_t, f_t = variants["E_base_test"], variants["E_taper_test"]
    b_tr, f_tr = variants["E_base_train"], variants["E_taper_train"]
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
            "E new-entry notional halved while equity >= 5% below its "
            "running peak; signals/exits/sizing otherwise unchanged. "
            "Rule verbatim from prior_research #8 (2026-12-11), one "
            "threshold/factor, one trial."),
        "data": {"common_days": n,
                 "from": _fmt_ms(common[0]) if common else None,
                 "to": _fmt_ms(common[-1]) if common else None,
                 "split_at": _fmt_ms(common[split]) if split < n else None,
                 "warmup_days": WARMUP_DAYS,
                 "folds": FOLDS, "fold_days": fold_len},
        "method": ("daily bars, common period all 6 symbols, 50/50 "
                   "chronological split, SINGLE 10,000 USDT account, "
                   "200-day signal warmup before each segment for BOTH "
                   "variants (cycle #8 setup), gate v2, fee 0.1%/side, "
                   "slippage proxy floor 5bp, signal at close fills "
                   "next open, 20% catastrophe stop; peak equity = "
                   "running daily mark-to-market peak starting at "
                   "10,000 (mirrors live peak_balance); 6 sequential "
                   "equal folds after the initial warmup, each cold "
                   "10,000 with preceding 200-day warmup"),
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "adopt_taper_live": all(checks.values()),
        "folds_dd_not_worse": folds_dd_ok,
        "folds_pnl_not_worse": folds_pnl_ok,
        "trials": ("1 hypothesis, 1 threshold/factor pair (5% / x0.5, "
                   "fixed before running); folds are a robustness "
                   "criterion, not a variant; DSR is measurement, "
                   "not a selection variant"),
        "variants": variants,
        "folds": folds,
        "deflated_sharpe": dsr_block,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle9.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle9.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def _row(name, v):
    return (f"| {name} | {v['period']} | {v['net_pnl']} | {v['trades']} | "
            f"{v['win_rate']:.1%} | {v['expectancy']} | {v['fees']} | "
            f"{v['max_drawdown_pct']:.1%} | {v['sharpe_ann']} | "
            f"{v['calmar']} | {v['final_balance']} | "
            f"{v['taper_shrinks']} | {v['mean_gross_pct']:.1%} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #9 検証結果: 戦略E DD逓減サイジング"
         "＋試行台帳/DSR（2026-12-14）",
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
         "最大DD | Sharpe(年率) | Calmar | 最終残高 | 逓減回数 | 平均グロス |",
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
              f"逓減 {v['taper_shrinks']}回 / "
              f"保有中央値 {v['median_hold_days']} 日 / "
              f"最大同時建玉 {v['max_concurrent']}"]
    L += ["", "## フォールド別（各 cold 10,000 + warmup 200日）", "",
          "| fold | base 純利益 | taper 純利益 | base 最大DD | "
          "taper 最大DD | base 取引 | taper 取引 |",
          "|---|---|---|---|---|---|---|"]
    for f in report["folds"]:
        b, t = f["base"], f["tapered"]
        L.append(f"| {f['fold']} | {b['net_pnl']} | {t['net_pnl']} | "
                 f"{b['max_drawdown_pct']:.1%} | "
                 f"{t['max_drawdown_pct']:.1%} | {b['trades']} | "
                 f"{t['trades']} |")
    dsr = report["deflated_sharpe"]
    L += ["", "## 試行台帳とDeflated Sharpe（E base test半分・日次）", "",
          f"対象: {dsr['series']}",
          f"台帳試行数（下限）: {dsr['ledger_trial_count_lower_bound']}",
          f"注意: {dsr['caveat']}", ""]
    for label, key in (("台帳N", "at_ledger_n"), ("N=50", "sensitivity_n50"),
                       ("N=100", "sensitivity_n100")):
        d = dsr[key]
        L.append(f"- {label} (N={d['n_trials']}): Sharpe年率 "
                 f"{d['sharpe_ann']} / 観測 {d['n_obs']}日 / "
                 f"歪度 {d['skew']} / 尖度 {d['kurtosis']} / "
                 f"帰無の期待最大Sharpe年率 "
                 f"{d['expected_max_sharpe_null_ann']} / "
                 f"PSR(>0) {d['psr_vs_zero']} / DSR {d['dsr']}")
    L += ["", "### 試行台帳", ""]
    for t in dsr["trial_ledger"]:
        L.append(f"- #{t['cycle']}: {t['hypothesis']} — {t['verdict']}")
    L += ["", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        ok = report["criteria_checks"][key]
        L.append(f"- {'PASS' if ok else 'FAIL'} {key}: {desc}")
    L += ["", f"フォールドDD非悪化: {report['folds_dd_not_worse']}/6、"
          f"純利益非悪化: {report['folds_pnl_not_worse']}/6",
          f"**採用判定: {'採用 (live-e2)' if report['adopt_taper_live'] else '不採用（ライブ変更なし）'}**",
          ""]
    return "\n".join(L)
