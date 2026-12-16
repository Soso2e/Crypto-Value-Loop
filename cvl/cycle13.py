"""Research cycle #13 (2026-12-16): E + funding-crowding entry block,
plus collector request-weight reduction (ops, cycle #12 next question).

Live observation (DB, 2026-12-16 13:02 UTC, trailing 24h): A live-v3
0 entries / 0 exits, equity 9,969.70 (cum 7 trades, 1 win, -30.30);
B live-v2 11 entries / 11 exits (8 wins, +76.66, all signal_exit),
3 open, equity 9,856.68 (cum closed 84, 50 wins, -153.43; the
2026-12-15 stop-loss cascade is partly retraced but B stays net
negative live, consistent with cycle #7/#12); D live-d1 / E live-e2
flat, 0 trades, 10,000.00 each; F live-f1 18 settlements in 24h
(+0.6871), cum 36 settlements funding +1.109 vs entry fees 10.0002,
equity 9,991.11, no liquidation warning. Halt: C manual stop only.
collect_error 2 (Binance -1003 IP ban, 2026-12-16 01:54 UTC).
Audit 24h: candidates 26 (all B), entries 11, gate rejections 15
(all B low_liquidity), no_signal skips 2,255.

HYPOTHESIS (ONE trial, fixed before running): E is long-only trend;
when perp longs are crowded -- trailing 21 settlements (7 days, the
window fixed in cycle #10) mean funding rate > 0.05%/8h, i.e. 5x the
0.01%/8h baseline, ~55%/yr paid by longs -- new E entries for that
symbol are skipped that day (exits, sizing incl. the live-e2 DD
taper, and thresholds unchanged; entry may happen on a later day if
the signal persists and funding cools). Crowded-long funding is the
standard positioning gauge this project already collects for F
(cycle #10/#11); it has never been used as an E entry condition.
No other threshold or window is tried.

Data rules fixed before running: funding = Binance archive monthly
fundingRate (cycle #10 route, cached under data/funding_cache,
through 2026-11). At an entry decision (daily close), use the last
21 settlements with settlement_time <= bar close_time; if fewer
than 21 exist, or the latest settlement is >24h before the decision
(archive delay / missing data), the entry is NOT blocked -- unknown
funding is not treated as crowded. Venue caveat: live would read
OKX settled rates from funding_rates (cycle #11 collection), the
backtest reads Binance archive; levels are comparable in sign/scale
but not identical, recorded not hidden.

Method: cycle #8/#9 setup exactly (single 10,000 USDT account,
common daily period all 6 symbols, chronological 50/50 train/test,
200-day signal warmup before each segment for BOTH variants, gate
v2, fee 0.1%/side, slippage proxy floor 5bp, signal at close fills
next open, 20% catastrophe stop, 6 sequential folds). Base = E with
live-e2 params (DD taper threshold 0.05, factor 0.5), because that
is the live strategy being improved; variant = base + funding block.
The test half has been used by cycles #4-#9; comparative evidence,
not proof. Trial ledger 16 -> 17.

PRE-REGISTERED ADOPTION CRITERIA (fixed before running; ALL required
to adopt live as live-e3, fresh 10,000 USDT account, DD halt stays
30%; E is flat with zero trades so no position is orphaned):
  1. test net PnL > 0 after costs
  2. test max DD at least 2pp below base test max DD
  3. test net PnL retains >= 70% of base test net PnL
     (if base <= 0, variant test net PnL must be >= base)
  4. test trades >= 30 and >= 50% of base test trades
  5. train net PnL > 0 and train max DD not worse than base by
     more than 1pp
  6. variant max DD <= base max DD in at least 4 of 6 folds
If any criterion fails, the block is NOT adopted and live E stays
live-e2 unchanged; no other threshold/window is tried on this data.

OPS COMPONENT (not a strategy trial): collector request reduction.
Measured facts: Binance spot klines weight is a flat 2 per request
regardless of limit (official docs), so lowering klines_limit
200 -> 100 would NOT reduce weight -- cycle #12's "limit review"
assumption is corrected. What reduces weight is fewer requests:
18/cycle (6 symbols x 15m/1h/1d) every 15 min = 36 weight/cycle,
trivial against the per-IP budget, so the -1003 bans are almost
certainly the shared egress IP, not this runner alone. Still,
fetching 1d 96x/day for one new bar/day is waste: because
upsert_candles is INSERT OR IGNORE, re-fetching while the latest
stored bar is still forming can add zero new rows (the forming bar
is already stored and never updated). collect_all now skips a
series whose latest stored close_time is still in the future.
Stored-data behaviour is identical; expected requests drop from
18/cycle to ~7.6/cycle (15m always new, 1h hourly, 1d daily).
Paper only; no order code exists here.
"""
from __future__ import annotations

import bisect
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .config import db_path
from .cycle10 import fetch_funding
from .cycle5 import _fmt_ms, run_portfolio
from .cycle6 import _calmar
from .cycle8 import _segment
from .strategies import MultiHorizonTrend

FUNDING_WINDOW = 21            # settlements (7 days at 8h), cycle #10
FUNDING_BLOCK_THRESHOLD = 0.0005  # 0.05%/8h = 5x baseline, ~55%/yr
FUNDING_MAX_STALE_MS = 24 * 3600 * 1000
WARMUP_DAYS = 200
FOLDS = 6

CRITERIA = {
    "test_pnl_positive": "test net PnL > 0 after costs",
    "test_dd_improves_2pp": "test max DD >= 2pp below base test max DD",
    "test_pnl_retained_70pct": (
        "test net PnL >= 70% of base (or >= base if base <= 0)"),
    "test_trades_kept": "test trades >= 30 and >= 50% of base test trades",
    "train_consistent": (
        "train net PnL > 0 and train max DD not worse than base by > 1pp"),
    "folds_dd_not_worse_4_of_6": (
        "variant max DD <= base max DD in at least 4 of 6 sequential folds"),
}


def trailing_funding_mean(settlements: list[tuple[int, float]],
                          decision_ms: int,
                          window: int = FUNDING_WINDOW) -> float | None:
    """Mean of the last `window` settlements at/before decision_ms.

    None when history is insufficient or stale (>24h since the latest
    settlement): unknown funding must not block entries."""
    times = [t for t, _ in settlements]
    idx = bisect.bisect_right(times, decision_ms)
    if idx < window:
        return None
    if decision_ms - times[idx - 1] > FUNDING_MAX_STALE_MS:
        return None
    rates = [r for _, r in settlements[idx - window:idx]]
    return sum(rates) / len(rates)


def make_entry_blocked(funding: dict[str, list[tuple[int, float]]]):
    """run_portfolio entry_blocked callable: (symbol, bar) -> bool."""
    def blocked(symbol: str, bar) -> bool:
        mean = trailing_funding_mean(
            funding.get(symbol, []), int(bar.close_time))
        return mean is not None and mean > FUNDING_BLOCK_THRESHOLD
    return blocked


def run_cycle13(cfg: dict, out_dir: str | Path | None = None,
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
    split = int(n * float(cfg.get("backtest", {}).get(
        "train_fraction", 0.5)))

    funding = {s: fetch_funding(s, Path(cache_dir)) for s in symbols}
    blocked_fn = make_entry_blocked(funding)

    strat = MultiHorizonTrend()
    # Base = live-e2 exactly (cycle #9 taper), variant adds the block.
    base_params = dict(strat.default_params,
                       dd_taper_threshold=0.05, dd_taper_factor=0.5)

    def run(start, end, use_block):
        seg, warm = _segment(series, symbols, start, end, WARMUP_DAYS)
        v = run_portfolio(
            seg, symbols, cfg, strat=strat, params=dict(base_params),
            warmup_days=warm,
            entry_blocked=blocked_fn if use_block else None)
        v["calmar"] = _calmar(v)
        return v

    variants = {}
    for half, (start, end) in (("train", (WARMUP_DAYS, split)),
                               ("test", (split, n))):
        variants[f"E_base_{half}"] = run(start, end, False)
        variants[f"E_funding_block_{half}"] = run(start, end, True)

    fold_start = WARMUP_DAYS
    fold_len = (n - fold_start) // FOLDS
    folds = []
    for k in range(FOLDS):
        start = fold_start + k * fold_len
        end = n if k == FOLDS - 1 else start + fold_len
        folds.append({
            "fold": k + 1,
            "base": run(start, end, False),
            "variant": run(start, end, True),
        })
    folds_dd_ok = sum(
        1 for f in folds
        if f["variant"]["max_drawdown_pct"] <= f["base"]["max_drawdown_pct"])
    folds_pnl_ok = sum(
        1 for f in folds
        if f["variant"]["net_pnl"] >= f["base"]["net_pnl"])

    b_t, v_t = variants["E_base_test"], variants["E_funding_block_test"]
    b_tr, v_tr = variants["E_base_train"], variants["E_funding_block_train"]
    checks = {
        "test_pnl_positive": v_t["net_pnl"] > 0,
        "test_dd_improves_2pp": (
            b_t["max_drawdown_pct"] - v_t["max_drawdown_pct"] >= 0.02),
        "test_pnl_retained_70pct": (
            v_t["net_pnl"] >= 0.70 * b_t["net_pnl"]
            if b_t["net_pnl"] > 0 else v_t["net_pnl"] >= b_t["net_pnl"]),
        "test_trades_kept": (
            v_t["trades"] >= 30 and v_t["trades"] >= 0.5 * b_t["trades"]),
        "train_consistent": (
            v_tr["net_pnl"] > 0
            and v_tr["max_drawdown_pct"] <= b_tr["max_drawdown_pct"] + 0.01),
        "folds_dd_not_worse_4_of_6": folds_dd_ok >= 4,
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "E_multi_horizon_trend",
        "hypothesis": (
            "Skip new E entries for a symbol while its trailing "
            "21-settlement (7d) mean funding rate > 0.05%/8h "
            "(5x baseline, ~55%/yr paid by longs); exits/sizing "
            "(incl. live-e2 DD taper)/thresholds unchanged. "
            "One threshold, one window, one trial."),
        "funding_coverage": {
            s: {"rows": len(v),
                "first": _fmt_ms(v[0][0]) if v else None,
                "last": _fmt_ms(v[-1][0]) if v else None}
            for s, v in funding.items()},
        "data": {"common_days": n,
                 "from": _fmt_ms(common[0]) if common else None,
                 "to": _fmt_ms(common[-1]) if common else None,
                 "split_at": _fmt_ms(common[split]) if split < n else None,
                 "warmup_days": WARMUP_DAYS,
                 "folds": FOLDS, "fold_days": fold_len},
        "method": ("daily bars, common period all 6 symbols, 50/50 "
                   "chronological split, SINGLE 10,000 USDT account "
                   "(live shape, cycle #5 engine), 200-day signal "
                   "warmup before each segment for BOTH variants, "
                   "base = live-e2 params (DD taper 5%/x0.5), gate v2, "
                   "fee 0.1%/side, slippage proxy floor 5bp, signal "
                   "at close fills next open, 20% catastrophe stop; "
                   "funding = Binance archive monthly fundingRate "
                   "(live would read OKX settled rates); unknown/"
                   "stale funding never blocks; 6 sequential folds"),
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "adopt_block_live": all(checks.values()),
        "folds_dd_not_worse": folds_dd_ok,
        "folds_pnl_not_worse": folds_pnl_ok,
        "trials": ("1 hypothesis, 1 threshold/window (fixed before "
                   "running); trial ledger 16 -> 17; folds are a "
                   "robustness criterion, not a variant"),
        "variants": variants,
        "folds": folds,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle13.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle13.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(name, v):
    return (f"| {name} | {v['period']} | {v['net_pnl']} | {v['trades']} | "
            f"{v['win_rate']:.1%} | {v['expectancy']} | {v['fees']} | "
            f"{v['max_drawdown_pct']:.1%} | {v['sharpe_ann']} | "
            f"{v['calmar']} | {v['final_balance']} | "
            f"{v.get('entry_blocked', 0)} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #13 検証結果: 戦略E + funding混雑ブロック"
         "（2026-12-16）", "",
         f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}",
         f"方法: {report['method']}",
         f"データ: 共通期間 {report['data']['common_days']} 日 "
         f"({report['data']['from']} .. {report['data']['to']}, "
         f"分割点 {report['data']['split_at']}, "
         f"warmup {report['data']['warmup_days']} 日, "
         f"フォールド {report['data']['folds']} × 約"
         f"{report['data']['fold_days']} 日)",
         f"試行数: {report['trials']}", "",
         "## 結果（単一口座10,000 USDT、base=live-e2）", "",
         "| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | "
         "最大DD | Sharpe(年率) | Calmar | 最終残高 | ブロック回数 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, v in report["variants"].items():
        L.append(_row(name, v))
    for name, v in report["variants"].items():
        L += ["", f"### {name} 銘柄別 / 年別エクイティ変化", "",
              ", ".join(f"{s} {d['net_pnl']} ({d['trades']}戦)"
                        for s, d in v["per_symbol"].items()),
              ", ".join(f"{y}: {d:+.2f}"
                        for y, d in v["per_year_equity_change"].items()),
              f"シグナル {v['signals']} / ゲート除外 {v['rejections']} / "
              f"fundingブロック {v.get('entry_blocked', 0)} / "
              f"逓減 {v['taper_shrinks']} / "
              f"保有中央値 {v['median_hold_days']} 日 / "
              f"最大同時建玉 {v['max_concurrent']}"]
    L += ["", "## 6分割フォールド（各cold 10,000、warmup 200日）", "",
          "| フォールド | 期間 | base純利益 | base最大DD | "
          "ブロック純利益 | ブロック最大DD | base取引 | ブロック取引 | "
          "ブロック回数 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for f in report["folds"]:
        b, x = f["base"], f["variant"]
        L.append(f"| {f['fold']} | {b['period']} | {b['net_pnl']} | "
                 f"{b['max_drawdown_pct']:.1%} | {x['net_pnl']} | "
                 f"{x['max_drawdown_pct']:.1%} | {b['trades']} | "
                 f"{x['trades']} | {x.get('entry_blocked', 0)} |")
    L += ["", f"DDが悪化しなかったフォールド: "
          f"{report['folds_dd_not_worse']}/6、"
          f"純利益が悪化しなかったフォールド: "
          f"{report['folds_pnl_not_worse']}/6（記述）",
          "", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        ok = report["criteria_checks"][key]
        L.append(f"- {'✅' if ok else '❌'} {desc}")
    L += ["", f"**判定: {'全基準通過 → ブロック採用可 (live-e3)' if report['adopt_block_live'] else '基準未達 → ブロック採用しない (live-e2不変)'}**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #13。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    root = Path(cfg["_project_root"])
    rep = run_cycle13(cfg, out_dir=root / "results",
                      cache_dir=root / "data" / "funding_cache")
    for name, v in rep["variants"].items():
        print(f"{name:24s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"Sharpe={v['sharpe_ann']} Calmar={v['calmar']} "
              f"blocked={v.get('entry_blocked', 0)} "
              f"final={v['final_balance']}")
    for f in rep["folds"]:
        b, x = f["base"], f["variant"]
        print(f"fold{f['fold']} {b['period']} base pnl={b['net_pnl']:10.2f} "
              f"DD={b['max_drawdown_pct']:.1%} | block pnl={x['net_pnl']:10.2f} "
              f"DD={x['max_drawdown_pct']:.1%} blocked={x.get('entry_blocked', 0)}")
    print("checks:", rep["criteria_checks"], "adopt:", rep["adopt_block_live"])
