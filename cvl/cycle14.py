"""Research cycle #14 (2026-12-17): is F's basis=0 model adequate?

Live observation (DB, 2026-12-17 13:01 UTC, trailing 24h): A live-v3
3 entries / 3 exits (2 wins, +15.51, all volume_drop_exit), equity
9,985.21 (cum 10 trades, 3 wins, -14.79); B live-v2 6 entries /
9 exits (3 wins, -12.21: signal_exit 7/-18.37, stop_loss 1/-21.16,
take_profit 1/+27.32), equity 9,834.35 (cum 93, 53 wins, -165.64;
signal_exit +184.92 vs stop_loss -377.89 -- the known B structure);
D live-d1 / E live-e2 flat, 10,000.00 each, 0 trades; F live-f1
18 settlements in 24h (+0.9885), cum 54 settlements funding +2.0975
vs entry fees 10.0002, equity 9,992.10, no liquidation warning.
Halt: C manual stop only; reconcile_diff 0.0 all strategies;
cvl-runner active, cycle 819. Audit 24h: candidates 45 (A 14 / B 31),
entries 9, exits 13, gate rejections 36 (all low_liquidity),
no_signal skips 2,556, collect_error 4 (Binance -1003 shared-IP ban).

HYPOTHESIS (ONE measurement trial, fixed before running; trial
ledger 17 -> 18): F (live-f1) marks both legs at the Binance spot
close, i.e. basis (perp premium over spot/index) is modelled as 0
(cycle #11 stated limit; cycle #13 next question (2) was live basis
measurement). Claim under test: including the historical daily
basis mark -- short-perp PnL approx -notional * delta(premium),
premium = Binance premiumIndexKlines daily close -- does not
materially change the always-on carry of cycle #10: net stays
positive in both halves, max DD stays within half of F's 10% DD
halt, and the cumulative basis PnL is smaller than half the
funding collected (model error smaller than half the edge).
Thresholds derive from the live halt (10%) and the funding edge,
not from the basis data (not yet looked at beyond one BTC month
used to verify the archive route exists).

Method: 6 symbols, capital 10,000, notional/symbol = capital/1.5/6
(cycle #10/#11 shape), round-trip fee 0.3% of notional per symbol
(entry at segment start / first data, exit at segment end).
Funding = Binance archive monthly fundingRate (cached, through
2026-11), aggregated by UTC day. Premium = Binance archive monthly
premiumIndexKlines 1d (new cache data/premium_cache). A symbol
contributes only on days where premium data exists (idle before,
same understatement convention as cycle #10). Chronological 50/50
train/test split on the union daily timeline; each half cold-starts
at 10,000 (entry premium = first bar open, then close-to-close).
Liquidation / margin top-up / venue failure remain unmodelled.

PRE-REGISTERED CRITERIA (ALL required to call basis=0 adequate):
  1. test net PnL incl. basis > 0
  2. test max DD incl. basis <= 5% (half of F's 10% DD halt)
  3. train net PnL incl. basis > 0 and train max DD <= 5%
  4. |test cumulative basis PnL| <= 50% of test funding collected
Pass: live F unchanged; basis collection deprioritised (equity
precision is adequate for halt purposes). Fail: live F still
unchanged today (this is measurement, not a strategy change), but
F equity/DD must be read as overstated-precision and live basis
measurement becomes the next cycle's job. No parameter is tuned.
Paper only; no order code exists here.
"""
from __future__ import annotations

import csv
import io
import json
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .cycle10 import CAPITAL, CAPITAL_PER_NOTIONAL, ROUND_TRIP_FEE, SYMBOLS
from .cycle10 import fetch_funding

PREMIUM_ARCHIVE = ("https://data.binance.vision/data/futures/um/monthly/"
                   "premiumIndexKlines")
DAY_MS = 86_400_000

CRITERIA = {
    "test_net_positive": "test net PnL incl. basis > 0",
    "test_dd_within_5pct": "test max DD incl. basis <= 5%",
    "train_consistent": "train net PnL incl. basis > 0 and train max DD <= 5%",
    "basis_smaller_than_half_edge":
        "|test cumulative basis PnL| <= 50% of test funding collected",
}


def fetch_premium(symbol: str, cache_dir: Path,
                  start: str = "2020-01", end: str = "2026-11"
                  ) -> list[tuple[int, float, float]]:
    """Daily premium bars [(open_time_ms, open, close)], archive-cached."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    rows: dict[int, tuple[float, float]] = {}
    y, m = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    while (y, m) <= (ey, em):
        ym = f"{y:04d}-{m:02d}"
        zpath = cache_dir / f"{symbol}-premiumIndexKlines-1d-{ym}.zip"
        if not zpath.exists():
            url = (f"{PREMIUM_ARCHIVE}/{symbol}/1d/"
                   f"{symbol}-1d-{ym}.zip")
            r = subprocess.run(
                ["curl", "-s", "-o", str(zpath), "-w", "%{http_code}",
                 "--max-time", "30", url],
                capture_output=True, text=True)
            if r.stdout.strip() != "200":
                zpath.unlink(missing_ok=True)
        if zpath.exists():
            with zipfile.ZipFile(zpath) as z:
                text = z.read(z.namelist()[0]).decode()
            for row in csv.reader(io.StringIO(text)):
                if not row or row[0] == "open_time":  # header in newer zips
                    continue
                rows[int(row[0])] = (float(row[1]), float(row[4]))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return [(t, o, c) for t, (o, c) in sorted(rows.items())]


def funding_by_day(series: list[tuple[int, float]]) -> dict[int, float]:
    """Sum settlement rates by UTC day start (ms)."""
    out: dict[int, float] = {}
    for t, rate in series:
        day = t - (t % DAY_MS)
        out[day] = out.get(day, 0.0) + rate
    return out


def run_segment(premium: dict[str, list[tuple[int, float, float]]],
                funding_daily: dict[str, dict[int, float]],
                start_ms: int, end_ms: int,
                include_basis: bool = True) -> dict:
    """Always-on carry over [start_ms, end_ms), daily marks.

    Basis PnL per symbol/day = -notional * (premium_close -
    prev_premium_close), first held day uses close - open. Funding
    counts only on days the symbol has premium data (held)."""
    notional = CAPITAL / CAPITAL_PER_NOTIONAL / len(SYMBOLS)
    fee_half = ROUND_TRIP_FEE / 2 * notional
    bars = {s: {t: (o, c) for t, o, c in premium.get(s, [])
                if start_ms <= t < end_ms} for s in SYMBOLS}
    days = sorted(set().union(*[set(b) for b in bars.values()])) \
        if any(bars.values()) else []
    equity = CAPITAL
    peak = CAPITAL
    max_dd = 0.0
    funding_sum = basis_sum = fees_sum = 0.0
    worst_day = 0.0
    entered: set[str] = set()
    prev_close: dict[str, float] = {}
    for day in days:
        day_pnl = 0.0
        for sym in SYMBOLS:
            bar = bars[sym].get(day)
            if bar is None:
                continue
            o, c = bar
            if sym not in entered:
                entered.add(sym)
                fees_sum += fee_half
                day_pnl -= fee_half
                prev_close[sym] = o
            if include_basis:
                bp = -notional * (c - prev_close[sym])
                basis_sum += bp
                day_pnl += bp
            prev_close[sym] = c
            fp = notional * funding_daily.get(sym, {}).get(day, 0.0)
            funding_sum += fp
            day_pnl += fp
        equity += day_pnl
        worst_day = min(worst_day, day_pnl)
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)
    for _sym in entered:
        equity -= fee_half
        fees_sum += fee_half
    peak = max(peak, equity)
    if peak > 0:
        max_dd = max(max_dd, (peak - equity) / peak)
    return {
        "net_pnl": round(equity - CAPITAL, 2),
        "final_equity": round(equity, 2),
        "max_dd_pct": round(max_dd * 100, 3),
        "funding_collected": round(funding_sum, 2),
        "basis_pnl": round(basis_sum, 2),
        "fees_paid": round(fees_sum, 2),
        "worst_day_pnl": round(worst_day, 2),
        "days": len(days),
        "symbols_entered": len(entered),
    }


def run_cycle14(out_dir: str | Path | None = None,
                funding_cache: str | Path = "data/funding_cache",
                premium_cache: str | Path = "data/premium_cache") -> dict:
    premium = {s: fetch_premium(s, Path(premium_cache)) for s in SYMBOLS}
    funding_daily = {s: funding_by_day(fetch_funding(s, Path(funding_cache)))
                     for s in SYMBOLS}
    all_days = sorted(set().union(
        *[set(t for t, _o, _c in premium[s]) for s in SYMBOLS]))
    split = all_days[len(all_days) // 2]
    start, end = all_days[0], all_days[-1] + DAY_MS
    fmt = lambda ms: datetime.fromtimestamp(  # noqa: E731
        ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    segments = {}
    for half, (a, b) in (("train", (start, split)), ("test", (split, end))):
        segments[half] = {
            "period": f"{fmt(a)}..{fmt(b - DAY_MS)}",
            "funding_only": run_segment(premium, funding_daily, a, b,
                                        include_basis=False),
            "incl_basis": run_segment(premium, funding_daily, a, b,
                                      include_basis=True),
        }
    tr, te = segments["train"]["incl_basis"], segments["test"]["incl_basis"]
    checks = {
        "test_net_positive": te["net_pnl"] > 0,
        "test_dd_within_5pct": te["max_dd_pct"] <= 5.0,
        "train_consistent": tr["net_pnl"] > 0 and tr["max_dd_pct"] <= 5.0,
        "basis_smaller_than_half_edge": (
            abs(te["basis_pnl"]) <= 0.5 * te["funding_collected"]
            if te["funding_collected"] > 0 else False),
    }
    coverage = {s: {"premium_days": len(premium[s]),
                    "first": fmt(premium[s][0][0]) if premium[s] else None,
                    "last": fmt(premium[s][-1][0]) if premium[s] else None,
                    "premium_close_min": round(min(c for _t, _o, c in premium[s]), 6) if premium[s] else None,
                    "premium_close_max": round(max(c for _t, _o, c in premium[s]), 6) if premium[s] else None}
                for s in SYMBOLS}
    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "F_funding_carry (basis=0 model adequacy)",
        "hypothesis": ("Including daily basis mark (-notional*dPremium) "
                       "does not materially change always-on carry: net>0 "
                       "both halves, max DD <=5% (half the 10% halt), "
                       "|basis PnL| <= 50% of funding in test."),
        "method": ("6 symbols, capital 10,000, notional=capital/1.5/6, "
                   "round-trip fee 0.3%; funding archive + premiumIndexKlines "
                   "1d archive, 50/50 chronological split "
                   f"({fmt(split)}), cold start per half."),
        "coverage": coverage,
        "segments": segments,
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "basis_model_adequate": all(checks.values()),
        "trial_ledger": "17 -> 18",
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle14.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "cycle14.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #14 検証結果（2026-12-17）: Fベーシス=0モデルの妥当性",
         "", f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}", f"方法: {report['method']}", "",
         "| 区間 | 期間 | 純利益(fundingのみ) | 最大DD(fundingのみ) | "
         "純利益(ベーシス込み) | 最大DD(ベーシス込み) | funding | ベーシス損益 | "
         "手数料 | 最悪日 |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for half in ("train", "test"):
        seg = report["segments"][half]
        f, b = seg["funding_only"], seg["incl_basis"]
        L.append(f"| {half} | {seg['period']} | {f['net_pnl']} | "
                 f"{f['max_dd_pct']}% | {b['net_pnl']} | {b['max_dd_pct']}% | "
                 f"{b['funding_collected']} | {b['basis_pnl']} | "
                 f"{b['fees_paid']} | {b['worst_day_pnl']} |")
    L += ["", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        L.append(f"- {'✅' if report['criteria_checks'][key] else '❌'} {desc}")
    L += ["", f"**判定: {'ベーシス=0モデルはhalt目的では妥当（ライブF不変）' if report['basis_model_adequate'] else 'ベーシス無視は妥当でない（ライブFは今日不変、次サイクルでライブ計測を実装）'}**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #14。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    root = Path(cfg["_project_root"])
    rep = run_cycle14(out_dir=root / "results",
                      funding_cache=root / "data" / "funding_cache",
                      premium_cache=root / "data" / "premium_cache")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
