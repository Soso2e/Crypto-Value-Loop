"""Research cycle #16 (2026-12-19): is F's liquidation warning adequate?

Live observation (DB, 2026-12-19 13:02 UTC, trailing 24h): A live-v3
11 entries / 11 exits (3 wins, -59.44, all volume_drop_exit), equity
9,908.89 (cum 22 trades, 6 wins, -91.11); B live-v2 0 entries / 1 exit
(1 win, +23.34 signal_exit), equity 9,741.65 (cum 100, 56 wins,
-258.35; signal_exit +191.75 vs stop_loss -477.42); D live-d1 /
E live-e2 flat, 10,000.00 each, 0 trades; F live-f1 18 settlements
in 24h (+1.5201), cum 90 settlements funding +5.0437 vs entry fees
10.0002, equity 9,995.04, no liquidation warning. Halt: C manual
stop only; reconcile_diff 0.0 all strategies; cvl-runner active,
cycle 990. Audit 24h: candidates 26 (A 25 / B 1), entries 11,
exits 12, gate rejections 15 (all low_liquidity), no_signal skips
3,240, collect_error 4 (Binance -1003 shared-IP ban x3, curl x1;
down from 16 yesterday).

HYPOTHESIS (ONE measurement trial, fixed before running; trial
ledger 19 -> 20; cycle #14/#15 next question: recheck F's
liquidation-distance warning with basis included): F's warning
fires when the perp short's unrealised loss reaches 80% of its 50%
margin, i.e. price +40% vs entry; approximate liquidation is +50%
(loss = 100% of margin, ignoring maintenance margin / funding /
fees, so real liquidation is somewhat earlier). The live warning
marks the perp leg at the SPOT price (basis=0). Claim under test:
(a) the spot-only warning precedes the liquidation level by at
least one day in almost all cases, (b) including basis in the mark
rarely changes the warning day, and (c) reaching the liquidation
level within a 90-day holding window is uncommon -- F exists to
not shrink sharply, and a liquidated leg breaks the hedge.

Method: entry cohorts = every symbol-day (6 symbols) with a spot
daily close and a premium close, restricted to cohorts with a full
90 calendar days of forward spot data. Entry at spot close; perp
entry = spot close * (1 + premium close). Forward scan days
t+1..t+90 using daily HIGH (live checks every 15 min, so intraday
excursions count): spot-only warning first high >= 1.40x entry,
liquidation level first high >= 1.50x entry; basis-included mark =
high * (1 + that day's premium close) vs 1.40x/1.50x perp entry
(premium intraday path unknown; days without premium data are
skipped for the basis mark only). Chronological 50/50 train/test
split on entry date. Overlapping cohorts are correlated: rates are
cohort shares, not independent probabilities. No margin top-up,
rebalancing or auto-close is modelled (live F has none).

PRE-REGISTERED CRITERIA (ALL required to call the warning design
adequate as-is):
  1. test: >=90% of cohorts reaching the liquidation level had the
     spot-only warning at least 1 day before the liquidation day
  2. test: basis-included warning day differs from spot-only in
     <=5% of cohorts that warned (either mark)
  3. train: criteria 1 and 2 also hold (consistency)
  4. test: <=5% of entry cohorts reach the liquidation level
     within 90 days
Pass: live F unchanged; warning design accepted. Fail on 1/2:
basis-included live marking becomes the next job. Fail on 4: the
margin/hedge design itself is tail-heavy; next cycle simulates
margin top-up / periodic rebalancing before any live change (fund
allocation changes need the user's approval). No parameter tuned.
Paper only; no order code exists here.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import datetime, timezone
from pathlib import Path

from .cycle10 import SYMBOLS
from .cycle14 import DAY_MS, fetch_premium

HORIZON_DAYS = 90
WARN_MULT = 1.40   # loss = 80% of 50% margin
LIQ_MULT = 1.50    # loss = 100% of 50% margin (approx; real is earlier)

CRITERIA = {
    "test_warning_lead": "test: >=90% of liquidation-level cohorts "
                         "warned (spot-only) >=1 day before",
    "test_basis_immaterial": "test: basis-included warning day "
                             "differs in <=5% of warned cohorts",
    "train_consistent": "train: warning-lead and basis criteria "
                        "also hold",
    "test_liquidation_uncommon": "test: <=5% of entry cohorts reach "
                                 "liquidation level within 90 days",
}


def first_crossing(entry_px: float, bars: list[tuple[int, float]],
                   mult: float) -> int | None:
    """Day offset (1-based index into bars) of first high >= mult*entry."""
    level = mult * entry_px
    for i, (_t, high) in enumerate(bars, start=1):
        if high >= level:
            return i
    return None


def cohort_outcomes(spot: dict[str, list[tuple[int, float, float]]],
                    premium: dict[str, dict[int, float]]) -> list[dict]:
    """spot[sym] = [(open_time_ms, high, close)] sorted; premium[sym]
    maps day ms -> premium close. Returns one dict per entry cohort."""
    out = []
    for sym in SYMBOLS:
        bars = spot.get(sym, [])
        prem = premium.get(sym, {})
        times = [t for t, _h, _c in bars]
        for i, (t, _high, close) in enumerate(bars):
            if t not in prem or close <= 0:
                continue
            if not times or times[-1] < t + HORIZON_DAYS * DAY_MS:
                continue  # require full forward window (no censoring)
            fwd = [(bt, bh) for bt, bh, _bc in bars[i + 1:]
                   if bt <= t + HORIZON_DAYS * DAY_MS]
            if not fwd:
                continue
            perp_entry = close * (1.0 + prem[t])
            basis_fwd = [(bt, bh * (1.0 + prem[bt])) for bt, bh in fwd
                         if bt in prem]
            out.append({
                "symbol": sym, "entry_time": t,
                "spot_warn": first_crossing(close, fwd, WARN_MULT),
                "spot_liq": first_crossing(close, fwd, LIQ_MULT),
                "basis_warn": first_crossing(perp_entry, basis_fwd,
                                             WARN_MULT),
                "basis_liq": first_crossing(perp_entry, basis_fwd,
                                            LIQ_MULT),
            })
    return out


def summarise(cohorts: list[dict]) -> dict:
    n = len(cohorts)
    liq = [c for c in cohorts if c["spot_liq"] is not None]
    warned = [c for c in cohorts
              if c["spot_warn"] is not None or c["basis_warn"] is not None]
    leads = [c["spot_liq"] - c["spot_warn"] for c in liq
             if c["spot_warn"] is not None]
    lead_ok = sum(1 for c in liq
                  if c["spot_warn"] is not None
                  and c["spot_liq"] - c["spot_warn"] >= 1)
    basis_diff = sum(1 for c in warned
                     if c["spot_warn"] != c["basis_warn"])
    return {
        "cohorts": n,
        "warned_cohorts": len(warned),
        "liquidation_cohorts": len(liq),
        "liquidation_rate_pct": round(100 * len(liq) / n, 3) if n else None,
        "warning_lead_ok_pct": (round(100 * lead_ok / len(liq), 2)
                                if liq else None),
        "median_lead_days": (statistics.median(leads) if leads else None),
        "basis_warn_day_diff_pct": (round(100 * basis_diff / len(warned), 3)
                                    if warned else None),
        "basis_liq_cohorts": sum(1 for c in cohorts
                                 if c["basis_liq"] is not None),
    }


def _lead_ok(s: dict) -> bool:
    return (s["warning_lead_ok_pct"] is not None
            and s["warning_lead_ok_pct"] >= 90.0)


def _basis_ok(s: dict) -> bool:
    return (s["basis_warn_day_diff_pct"] is not None
            and s["basis_warn_day_diff_pct"] <= 5.0)


def run_cycle16(out_dir: str | Path | None = None,
                db_path: str | Path = "data/cvl.db",
                premium_cache: str | Path = "data/premium_cache") -> dict:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    spot = {}
    for sym in SYMBOLS:
        spot[sym] = [(int(t), float(h), float(c)) for t, h, c in conn.execute(
            "SELECT open_time, high, close FROM candles"
            " WHERE symbol=? AND interval='1d' ORDER BY open_time", (sym,))]
    conn.close()
    premium = {s: {t: c for t, _o, c in fetch_premium(s, Path(premium_cache))}
               for s in SYMBOLS}
    cohorts = cohort_outcomes(spot, premium)
    entry_days = sorted({c["entry_time"] for c in cohorts})
    split = entry_days[len(entry_days) // 2]
    fmt = lambda ms: datetime.fromtimestamp(  # noqa: E731
        ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    halves = {}
    for half, sel in (("train", [c for c in cohorts
                                 if c["entry_time"] < split]),
                      ("test", [c for c in cohorts
                                if c["entry_time"] >= split])):
        halves[half] = summarise(sel)
        halves[half]["per_symbol_liquidation_rate_pct"] = {
            s: summarise([c for c in sel if c["symbol"] == s])[
                "liquidation_rate_pct"] for s in SYMBOLS}
    tr, te = halves["train"], halves["test"]
    checks = {
        "test_warning_lead": _lead_ok(te),
        "test_basis_immaterial": _basis_ok(te),
        "train_consistent": _lead_ok(tr) and _basis_ok(tr),
        "test_liquidation_uncommon": (
            te["liquidation_rate_pct"] is not None
            and te["liquidation_rate_pct"] <= 5.0),
    }
    report = {
        "generated_at": datetime.now(timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"),
        "strategy": "F_funding_carry (liquidation warning adequacy)",
        "hypothesis": ("Spot-only +40% warning precedes the +50% "
                       "liquidation level by >=1 day in >=90% of cases; "
                       "basis-included marking rarely changes the "
                       "warning day (<=5%); liquidation level reached "
                       "within 90 days by <=5% of entry cohorts."),
        "method": (f"Entry cohorts every symbol-day with spot+premium "
                   f"data and full {HORIZON_DAYS}d forward window; "
                   f"daily-high scan; warn {WARN_MULT}x / liquidation "
                   f"{LIQ_MULT}x entry; 50/50 split on entry date "
                   f"({fmt(split)}). Overlapping cohorts correlated."),
        "entry_period": f"{fmt(entry_days[0])}..{fmt(entry_days[-1])}",
        "halves": halves,
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "warning_adequate": all(checks.values()),
        "trial_ledger": "19 -> 20",
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle16.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle16.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #16 検証結果（2026-12-19）: F清算警告の妥当性",
         "", f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}", f"方法: {report['method']}",
         f"エントリー期間: {report['entry_period']}", "",
         "| 区間 | コホート | 警告到達 | 清算水準到達 | 清算到達率 | "
         "警告リード≥1日 | リード中央値(日) | ベーシスで警告日変化 |",
         "|---|---|---|---|---|---|---|---|"]
    for half in ("train", "test"):
        s = report["halves"][half]
        L.append(f"| {half} | {s['cohorts']} | {s['warned_cohorts']} | "
                 f"{s['liquidation_cohorts']} | "
                 f"{s['liquidation_rate_pct']}% | "
                 f"{s['warning_lead_ok_pct']}% | {s['median_lead_days']} | "
                 f"{s['basis_warn_day_diff_pct']}% |")
    L += ["", "銘柄別 清算到達率（test）: " + ", ".join(
        f"{s} {v}%" for s, v in report["halves"]["test"][
            "per_symbol_liquidation_rate_pct"].items()),
        "", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        L.append(f"- {'✅' if report['criteria_checks'][key] else '❌'} {desc}")
    L += ["", f"**判定: {'警告設計は現行で妥当（ライブF不変）' if report['warning_adequate'] else '警告/証拠金設計に課題あり（ライブFは今日不変、次サイクルで対策を検証）'}**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #16。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    root = Path(cfg["_project_root"])
    rep = run_cycle16(out_dir=root / "results",
                      db_path=root / "data" / "cvl.db",
                      premium_cache=root / "data" / "premium_cache")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
