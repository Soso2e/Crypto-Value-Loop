"""Research cycle #19 (2026-12-21): are D/E's zero live trades normal?

Live observation (DB, 2026-12-21 13:02 UTC, trailing 24h, cycle 1140,
cvl-runner active): A live-v3 0 entries / 0 exits, equity 9,908.89
(cum 22 trades, 6 wins, -91.11, all volume_drop_exit). B live-v2
9 entries / 7 exits (3 wins, -24.38, all signal_exit), 3 open
(ETH/SOL/SOL), equity 9,668.34 (cum 115, 64 wins, -278.59;
signal_exit +171.51 / stop_loss -477.42 / take_profit +27.32).
D live-d1 / E live-e2 flat at 10,000.00 each, 0 trades cumulative.
F live-f2 (early rebalance since cycle #18 today) 18 settlements
+1.0860 in 24h, cum 126 settlements funding +7.5913 vs fees 10.0002,
equity 9,997.59, 0 rebalances yet, no liquidation warning.
Halt: C manual stop only; reconcile_diff 0.0 all strategies.
Audit 24h: candidates 34 (all B) / entries 9 / exits 7 / gate
rejections 25 (all B low_liquidity) / no_signal skips 2,422
(D and E 438 each = every symbol every cycle) / collect_error 12
(Binance -1003 shared-IP ban).

D has been live since 2026-12-11 13:14 UTC (10.0 days) and E since
2026-12-12 15:22 UTC as live-e1, continuing as live-e2 from
2026-12-14 (8.9 days; signal definition unchanged by the taper,
which only sizes entries). Neither has ever produced a live entry
candidate, so the D/E forward A/B selection criterion (#6 hand-off)
still cannot be set. Before waiting indefinitely, measure whether
a 9-10 day cold-start wait is historically ordinary for these exact
signal definitions, or an anomaly (implementation bug / regime
collapse) that needs investigation. Audit already rules out the
risk gate as the cause: D/E never reached it (all no_signal).

HYPOTHESIS (ONE measurement trial, fixed before running; trial
ledger 21 -> 22): D/E's zero live trades so far are consistent with
their historical entry-signal behaviour -- a cold start typically
waits at least this long for the first any-symbol entry signal, and
entry-signal frequency has not collapsed in the recent half of
history. No parameter is tuned and no live change follows from
either outcome today; a fail means investigate (bug/regime) and
report, not loosen thresholds on the same data.

Method: common daily bars for the 6 symbols (same alignment as
cycle #15), closed bars only, 200-day warmup. For each strategy
(D live-d1 params; E live-e2 params -- the dd taper does not affect
signals) compute per-day entry_signal per symbol and the
any-symbol OR series. Cold-start waiting time for a start day s =
days from s to the first any-symbol signal day >= s (0 = signal on
the start day itself). Starts are restricted to days with >= 180
days of remaining data so long waits are not censored by the data
end; starts split 50/50 by time into train/test. Overlapping
starts are correlated, so shares are start-day shares, not
independent probabilities. Also report entry-signal day frequency
per half and the current per-symbol signal snapshot (D 28-day
trailing return vs +1% entry threshold; E horizon votes/score vs
entry score +2) on the latest closed daily bar.

PRE-REGISTERED CRITERIA (ALL required to call the live zero-trade
spell "historically ordinary"):
  1. D live wait (10 days) <= test-half p90 cold-start wait
  2. E live wait (9 days, rounded up) <= test-half p90 wait
  3. test entry-signal day frequency >= 0.5 x train frequency,
     for both D and E (no regime collapse in signal supply)
Paper only; no order code exists here.
"""
from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .config import db_path
from .cycle5 import _fmt_ms
from .strategies import DailyTrendMomentum, MultiHorizonTrend

WARMUP_DAYS = 200
MIN_REMAINING_DAYS = 180
LIVE_WAIT_DAYS = {"D_daily_trend": 10, "E_multi_horizon_trend": 9}

CRITERIA = {
    "d_live_wait_within_test_p90":
        "D live wait 10d <= test p90 cold-start wait",
    "e_live_wait_within_test_p90":
        "E live wait 9d <= test p90 cold-start wait",
    "signal_frequency_not_collapsed":
        "test signal-day frequency >= 0.5x train, both D and E",
}


def waiting_times(signal_days: list[bool], starts: list[int]) -> list[int]:
    """Days from each start to the first True at or after it.

    Starts with no later True are dropped (caller restricts starts
    so this only happens for genuinely signal-free tails).
    """
    nxt: list[int | None] = [None] * (len(signal_days) + 1)
    upcoming = None
    for i in range(len(signal_days) - 1, -1, -1):
        if signal_days[i]:
            upcoming = i
        nxt[i] = upcoming
    out = []
    for s in starts:
        if 0 <= s < len(signal_days) and nxt[s] is not None:
            out.append(nxt[s] - s)
    return out


def percentile(values: list[int], q: float) -> float | None:
    """Nearest-rank percentile (q in [0, 1])."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-int(q * 100) * len(ordered) // 100))
    return float(ordered[min(rank, len(ordered)) - 1])


def wait_summary(waits: list[int], live_wait: int) -> dict:
    if not waits:
        return {"starts": 0}
    return {
        "starts": len(waits),
        "median_days": statistics.median(waits),
        "mean_days": round(statistics.fmean(waits), 2),
        "p75_days": percentile(waits, 0.75),
        "p90_days": percentile(waits, 0.90),
        "p95_days": percentile(waits, 0.95),
        "max_days": max(waits),
        "share_waiting_longer_than_live": round(
            sum(1 for w in waits if w > live_wait) / len(waits), 4),
        "share_zero_wait": round(
            sum(1 for w in waits if w == 0) / len(waits), 4),
    }


def no_signal_spells(signal_days: list[bool],
                     warmup: int = WARMUP_DAYS) -> list[int]:
    """Lengths of completed no-signal spells after warmup.

    A spell is a maximal run of False days bounded by signal days
    (or the warmup boundary). The trailing, still-open spell at the
    data end is excluded here and reported separately as the
    current spell, since its final length is unknown.
    """
    spells, run = [], 0
    for v in signal_days[warmup:]:
        if v:
            if run:
                spells.append(run)
            run = 0
        else:
            run += 1
    return spells


def signal_series(series: dict, symbols: list, strat, params: dict,
                  warmup: int = WARMUP_DAYS) -> list[bool]:
    """Any-symbol entry-signal OR series, False during warmup."""
    n = len(series[symbols[0]]) if symbols else 0
    out = [False] * n
    for symbol in symbols:
        candles = series[symbol]
        for i in range(warmup, n):
            if not out[i] and strat.entry_signal(candles, i, params):
                out[i] = True
    return out


def run_cycle19(cfg: dict, out_dir: str | Path | None = None) -> dict:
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

    d_strat, e_strat = DailyTrendMomentum(), MultiHorizonTrend()
    e_params = dict(e_strat.default_params,
                    dd_taper_threshold=0.05, dd_taper_factor=0.5)
    strategies = [
        ("D_daily_trend", d_strat, dict(d_strat.default_params)),
        ("E_multi_horizon_trend", e_strat, e_params),
    ]

    last_start = n - MIN_REMAINING_DAYS
    split = (WARMUP_DAYS + last_start) // 2
    train_starts = list(range(WARMUP_DAYS, split))
    test_starts = list(range(split, last_start))

    per_strategy = {}
    for name, strat, params in strategies:
        sig = signal_series(series, symbols, strat, params)
        live_wait = LIVE_WAIT_DAYS[name]
        train_waits = waiting_times(sig, train_starts)
        test_waits = waiting_times(sig, test_starts)
        train_freq = (sum(sig[WARMUP_DAYS:split])
                      / max(1, split - WARMUP_DAYS))
        test_freq = (sum(sig[split:last_start])
                     / max(1, last_start - split))
        per_strategy[name] = {
            "live_wait_days": live_wait,
            "train": wait_summary(train_waits, live_wait),
            "test": wait_summary(test_waits, live_wait),
            "train_signal_day_frequency": round(train_freq, 4),
            "test_signal_day_frequency": round(test_freq, 4),
            "signal_days_total": sum(sig),
            "last_signal_day": _fmt_ms(
                common[max(i for i, v in enumerate(sig) if v)])
            if any(sig) else None,
            # Descriptive only (not a pre-registered criterion):
            # how long the current no-signal spell already is vs
            # completed historical spells. Live deployment happened
            # inside this spell, so the live wait understates it.
            "current_no_signal_spell_days": (
                n - 1 - max(i for i, v in enumerate(sig) if v))
            if any(sig) else None,
            "completed_spells": len(no_signal_spells(sig)),
            "longest_completed_spell_days": max(
                no_signal_spells(sig), default=None),
            "p95_completed_spell_days": percentile(
                no_signal_spells(sig), 0.95),
        }

    # Current snapshot on the latest closed daily bar.
    snapshot = {}
    for symbol in symbols:
        candles = series[symbol]
        i = n - 1
        d_ret = d_strat._trailing_return(
            candles, i, dict(d_strat.default_params))
        horizons = {}
        for lb in e_strat.default_params["horizons_days"]:
            horizons[f"{lb}d"] = round(
                candles[i].close / candles[i - int(lb)].close - 1.0, 4)
        snapshot[symbol] = {
            "close": candles[i].close,
            "d_trailing_28d_return": round(d_ret, 4)
            if d_ret is not None else None,
            "e_horizon_returns": horizons,
            "e_score": e_strat.score(candles, i, e_params),
        }

    d, e = per_strategy["D_daily_trend"], per_strategy[
        "E_multi_horizon_trend"]
    checks = {
        "d_live_wait_within_test_p90":
            d["live_wait_days"] <= (d["test"]["p90_days"] or -1),
        "e_live_wait_within_test_p90":
            e["live_wait_days"] <= (e["test"]["p90_days"] or -1),
        "signal_frequency_not_collapsed": all(
            s["test_signal_day_frequency"]
            >= 0.5 * s["train_signal_day_frequency"]
            for s in per_strategy.values()),
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "D/E cold-start waiting time (zero live trades)",
        "hypothesis": (
            "D (10d live) / E (9d live) zero trades are historically "
            "ordinary: live waits within test p90 cold-start wait and "
            "signal-day frequency not collapsed vs train."),
        "data": {"common_days": n,
                 "from": _fmt_ms(common[0]) if common else None,
                 "to": _fmt_ms(common[-1]) if common else None,
                 "warmup_days": WARMUP_DAYS,
                 "split_day": _fmt_ms(common[split]) if common else None,
                 "min_remaining_days": MIN_REMAINING_DAYS},
        "method": (
            "any-symbol entry-signal OR series on common closed daily "
            "bars (200d warmup); cold-start wait = days from start to "
            "first signal day; starts need >=180d remaining data, "
            "split 50/50 by time; overlapping starts are correlated"),
        "per_strategy": per_strategy,
        "current_snapshot": snapshot,
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "zero_trades_historically_ordinary": all(checks.values()),
        "trial_ledger": "21 -> 22",
        "caveat": (
            "signal presence is necessary, not sufficient, for a live "
            "entry (risk gate/sizing could still block; audit shows "
            "D/E never reached the gate). Waiting-time shares are "
            "overlapping-start shares, not independent probabilities. "
            "History includes the live period itself."),
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle19.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle19.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #19 検証結果（2026-12-21）: "
         "D/Eライブ取引ゼロは通常か（コールドスタート待ち時間）",
         "", f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}",
         f"方法: {report['method']}", "",
         "| 戦略 | 半分 | 開始日数 | 待ち中央値 | 平均 | p75 | p90 | "
         "p95 | 最大 | ライブ待ち超の割合 | シグナル日頻度 |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, s in report["per_strategy"].items():
        for half in ("train", "test"):
            w = s[half]
            L.append(
                f"| {name} | {half} | {w['starts']} | "
                f"{w['median_days']}日 | {w['mean_days']}日 | "
                f"{w['p75_days']:.0f}日 | {w['p90_days']:.0f}日 | "
                f"{w['p95_days']:.0f}日 | {w['max_days']}日 | "
                f"{w['share_waiting_longer_than_live']:.1%} | "
                f"{s[half + '_signal_day_frequency']:.1%} |")
    L += ["", "## 現在のシグナル空白期間（記述統計、事前登録基準外）", ""]
    for name, s in report["per_strategy"].items():
        L.append(
            f"- {name}: 最終シグナル日 {s['last_signal_day']}、"
            f"現在の空白 {s['current_no_signal_spell_days']}日"
            f"（継続中）／完了済み空白 {s['completed_spells']}件、"
            f"最長 {s['longest_completed_spell_days']}日、"
            f"p95 {s['p95_completed_spell_days']:.0f}日")
    L += ["", "## 現在のシグナルスナップショット（直近確定日足）", "",
          "| 銘柄 | 終値 | D 28日リターン（建玉>+1%） | "
          "E 7/14/28日 | Eスコア（建玉>=+2） |",
          "|---|---|---|---|---|"]
    for symbol, s in report["current_snapshot"].items():
        h = s["e_horizon_returns"]
        L.append(f"| {symbol} | {s['close']} | "
                 f"{s['d_trailing_28d_return']:.2%} | "
                 f"{h['7d']:.2%} / {h['14d']:.2%} / {h['28d']:.2%} | "
                 f"{s['e_score']} |")
    L += ["", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        L.append(f"- {'✅' if report['criteria_checks'][key] else '❌'} "
                 f"{desc}")
    verdict = ("D/Eの取引ゼロは歴史的に通常の範囲（ライブ不変）"
               if report["zero_trades_historically_ordinary"] else
               "D/Eの取引ゼロは歴史的に異例（要調査、ライブ不変）")
    L += ["", f"**判定: {verdict}**", "",
          f"留保: {report['caveat']}",
          "採否の最終記録は docs/research_cycle.md のサイクル #19。",
          "本結果は過去データに対する仮想検証であり、将来の収益を"
          "保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    root = Path(cfg["_project_root"])
    rep = run_cycle19(cfg, out_dir=root / "results")
    print(json.dumps({k: rep[k] for k in
                      ("per_strategy", "current_snapshot",
                       "criteria_checks",
                       "zero_trades_historically_ordinary")},
                     ensure_ascii=False, indent=2))
