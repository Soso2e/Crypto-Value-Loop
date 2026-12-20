"""Research cycle #17 (2026-12-20): F margin-management simulation.

Live observation (DB, 2026-12-20 13:02 UTC, trailing 24h): A live-v3
0 entries / 0 exits, equity 9,908.89 (cum 22 trades, 6 wins, -91.11);
B live-v2 9 entries / 8 exits (5 wins, +4.14, all signal_exit), 1 open
(BTC), equity 9,746.00 (cum 108, 61 wins, -254.21; signal_exit
+195.89 vs stop_loss -477.42); D live-d1 / E live-e2 flat, 10,000.00
each, 0 trades; F live-f1 18 settlements in 24h (+1.4616), cum 108
settlements funding +6.5053 vs entry fees 10.0002, equity 9,996.51,
no liquidation warning. Halt: C manual stop only; reconcile_diff 0.0
all strategies; cvl-runner active, cycle 1068. Audit 24h: candidates
28 (all B), entries 9, exits 8, gate rejections 19 (all
low_liquidity), no_signal skips 2,658, collect_error 10 (Binance
-1003 shared-IP ban).

HYPOTHESIS (ONE measurement trial, fixed before running; trial
ledger 20 -> 21; cycle #16 next question, approved by the user):
cycle #16 showed that with isolated 50% margin and no top-up, 27.2%
of test entry cohorts reach the +50% liquidation level within 90
days. Live F holds no idle reserve (spot 1.0 + margin 0.5 = the full
1.5x allocated capital), so a top-up needs EXTERNAL cash, while a
proportional trim of both legs (rebalance) needs none but shrinks
the carry. Claim under test: acting once a day at the close when the
margin ratio falls to the warning level (loss = 80% of margin,
ratio 1/14 = 7.14%, i.e. price +40% from the last reset) -- either
topping up to restore 50% margin ratio, or trimming both legs to
restore it -- brings the 90-day liquidation cohort share down to
the <=5% bar that #16 failed; and if the warning level is too late
for a once-daily check, trimming earlier (margin ratio 25%, half
the margin consumed, price +20% from reset) does, while retaining
at least half the carry on average.

Method: same entry cohorts as #16 (every symbol-day with spot +
premium data, full 90d forward window, 50/50 split on entry date).
Normalised per cohort: entry price 1, qty 1, notional 1, margin
posted 0.5, allocated capital 1.5. Each forward day, liquidation is
checked FIRST on the daily high (margin remaining <= 0, maintenance
margin ignored as in #16, so real liquidation is somewhat earlier);
then the policy acts at the daily close if the margin ratio is at or
below its trigger. Top-up: add external cash to restore margin
ratio 50% of current notional; cumulative external cash is tracked
as % of the 1.5 allocated capital. Rebalance: trim both legs to
the qty whose 50% margin equals the margin remaining (0.15% fee on
trimmed notional, the live entry-fee rate); remaining qty share is
the retained carry capacity. Funding income and basis are ignored
(funding credited to the perp account would only help; basis was
small outside tails in #14/#16). Overlapping cohorts are
correlated: rates are cohort shares, not independent probabilities.
Once-daily close execution is the human/agent reaction model; an
automated intraday top-up would do better, and that gap is part of
what is being measured.

PRE-REGISTERED CRITERIA:
  1. test: rebalance-at-warning liquidation share <=5%
  2. test: top-up-at-warning liquidation share <=5%
  3. test: rebalance-early (25% ratio) liquidation share <=5% AND
     mean remaining qty share >=50%
  4. train: rebalance-early liquidation share <=5% (consistency)
  5. test: top-up-at-warning 95th-percentile cumulative external
     cash <=50% of allocated capital (affordability bar)
No live change today regardless of outcome: margin/fund-allocation
policy is the user's approval matter (#16). A passing policy becomes
a proposal with these numbers; a failing one retires the
once-daily-reaction design. No parameter tuned. Paper only.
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
MARGIN_RATIO = 0.50          # restored margin ratio after an action
WARN_RATIO = 1.0 / 14.0      # loss = 80% of 50% margin at +40%
EARLY_RATIO = 0.25           # half the margin consumed at +20%
TRIM_FEE_RATE = 0.0015       # live entry-fee rate on trimmed notional
ALLOCATED = 1.5              # spot 1.0 + margin 0.5, per unit notional

# name -> (kind, trigger margin ratio); kind None = baseline
POLICIES = {
    "baseline": (None, None),
    "topup_warn": ("topup", WARN_RATIO),
    "rebalance_warn": ("rebalance", WARN_RATIO),
    "rebalance_early": ("rebalance", EARLY_RATIO),
}

CRITERIA = {
    "test_rebalance_warn_liq": "test: rebalance-at-warning "
                               "liquidation share <=5%",
    "test_topup_warn_liq": "test: top-up-at-warning liquidation "
                           "share <=5%",
    "test_rebalance_early": "test: rebalance-early liquidation "
                            "share <=5% and mean remaining qty >=50%",
    "train_rebalance_early_liq": "train: rebalance-early "
                                 "liquidation share <=5%",
    "test_topup_affordable": "test: top-up-at-warning p95 cumulative "
                             "external cash <=50% of allocated capital",
}


def simulate(entry_close: float, fwd: list[tuple[int, float, float]],
             policy: str) -> dict:
    """One cohort under one policy. fwd = [(t, high, close)] forward
    days. Prices normalised by entry_close."""
    kind, trigger = POLICIES[policy]
    q = 1.0            # remaining hedge qty (entry units)
    ref = 1.0          # price multiple at last reset
    posted = 0.5       # margin cash posted (before unrealised loss)
    actions = 0
    topup_total = 0.0  # external cash added, per unit notional
    liquidated = False
    liq_day = None
    for i, (_t, high, close) in enumerate(fwd, start=1):
        m_high = high / entry_close
        if posted - q * (m_high - ref) <= 1e-12:
            liquidated = True
            liq_day = i
            q = 0.0
            break
        if kind is None:
            continue
        m = close / entry_close
        remaining = posted - q * (m - ref)
        if remaining / (q * m) > trigger + 1e-12:
            continue
        actions += 1
        if kind == "topup":
            target = MARGIN_RATIO * q * m
            topup_total += target - remaining
            posted = target
            ref = m
        else:  # rebalance: trim both legs, no external cash
            q_new = remaining / (MARGIN_RATIO * m)
            fee = TRIM_FEE_RATE * (q - q_new) * m
            remaining -= fee
            if remaining <= 0:
                liquidated = True
                liq_day = i
                q = 0.0
                break
            q = remaining / (MARGIN_RATIO * m)
            posted = remaining
            ref = m
    return {"liquidated": liquidated, "liq_day": liq_day,
            "actions": actions, "topup_total": topup_total,
            "remaining_qty": q}


def cohort_outcomes(spot: dict[str, list[tuple[int, float, float]]],
                    premium: dict[str, dict[int, float]]) -> list[dict]:
    """Same cohort selection as cycle #16; runs every policy."""
    out = []
    for sym in SYMBOLS:
        bars = spot.get(sym, [])
        prem = premium.get(sym, {})
        times = [t for t, _h, _c in bars]
        for i, (t, _high, close) in enumerate(bars):
            if t not in prem or close <= 0:
                continue
            if not times or times[-1] < t + HORIZON_DAYS * DAY_MS:
                continue
            fwd = [(bt, bh, bc) for bt, bh, bc in bars[i + 1:]
                   if bt <= t + HORIZON_DAYS * DAY_MS]
            if not fwd:
                continue
            out.append({
                "symbol": sym, "entry_time": t,
                "policies": {name: simulate(close, fwd, name)
                             for name in POLICIES},
            })
    return out


def _pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = min(len(s) - 1, int(p / 100 * len(s)))
    return s[k]


def summarise(cohorts: list[dict]) -> dict:
    n = len(cohorts)
    out = {"cohorts": n, "policies": {}}
    for name in POLICIES:
        rows = [c["policies"][name] for c in cohorts]
        liq = sum(1 for r in rows if r["liquidated"])
        acted = [r for r in rows if r["actions"] > 0]
        topups = [100 * r["topup_total"] / ALLOCATED for r in rows]
        entry = {
            "liquidation_cohorts": liq,
            "liquidation_rate_pct": round(100 * liq / n, 3) if n else None,
            "acted_pct": round(100 * len(acted) / n, 2) if n else None,
            "mean_actions": round(statistics.mean(
                [r["actions"] for r in rows]), 3) if n else None,
            "mean_remaining_qty_pct": round(100 * statistics.mean(
                [r["remaining_qty"] for r in rows]), 2) if n else None,
            "median_remaining_qty_pct": round(100 * statistics.median(
                [r["remaining_qty"] for r in rows]), 2) if n else None,
        }
        if name.startswith("topup"):
            entry["topup_pct_of_allocated_mean"] = round(
                statistics.mean(topups), 2) if n else None
            entry["topup_pct_of_allocated_p95"] = round(
                _pct(topups, 95), 2) if n else None
            entry["topup_pct_of_allocated_max"] = round(
                max(topups), 2) if n else None
        out["policies"][name] = entry
    return out


def run_cycle17(out_dir: str | Path | None = None,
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
            name: {s: summarise([c for c in sel if c["symbol"] == s])[
                       "policies"][name]["liquidation_rate_pct"]
                   for s in SYMBOLS}
            for name in ("baseline", "rebalance_early")}
    tr, te = halves["train"]["policies"], halves["test"]["policies"]

    def liq_ok(p: dict) -> bool:
        return (p["liquidation_rate_pct"] is not None
                and p["liquidation_rate_pct"] <= 5.0)

    checks = {
        "test_rebalance_warn_liq": liq_ok(te["rebalance_warn"]),
        "test_topup_warn_liq": liq_ok(te["topup_warn"]),
        "test_rebalance_early": (
            liq_ok(te["rebalance_early"])
            and te["rebalance_early"]["mean_remaining_qty_pct"] >= 50.0),
        "train_rebalance_early_liq": liq_ok(tr["rebalance_early"]),
        "test_topup_affordable": (
            te["topup_warn"]["topup_pct_of_allocated_p95"] is not None
            and te["topup_warn"]["topup_pct_of_allocated_p95"] <= 50.0),
    }
    report = {
        "generated_at": datetime.now(timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"),
        "strategy": "F_funding_carry (margin-management simulation)",
        "hypothesis": ("Once-daily action at the warning margin ratio "
                       "(7.14%) -- top-up or proportional trim -- "
                       "brings the 90-day liquidation cohort share "
                       "to <=5%; trimming earlier (25% ratio) does "
                       "so while retaining >=50% mean carry."),
        "method": (f"Entry cohorts as cycle #16 (full {HORIZON_DAYS}d "
                   f"forward window; 50/50 split on entry date "
                   f"{fmt(split)}); liquidation checked on daily high "
                   f"before the close action; funding/basis ignored. "
                   f"Overlapping cohorts correlated."),
        "entry_period": f"{fmt(entry_days[0])}..{fmt(entry_days[-1])}",
        "halves": halves,
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "any_policy_passes": any(checks[k] for k in (
            "test_rebalance_warn_liq", "test_topup_warn_liq",
            "test_rebalance_early")),
        "trial_ledger": "20 -> 21",
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle17.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle17.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #17 検証結果（2026-12-20）: F証拠金管理シミュレーション",
         "", f"生成: {report['generated_at']}",
         f"仮説: {report['hypothesis']}", f"方法: {report['method']}",
         f"エントリー期間: {report['entry_period']}", ""]
    for half in ("train", "test"):
        s = report["halves"][half]
        L += [f"## {half}（{s['cohorts']}コホート）", "",
              "| 政策 | 清算到達率 | 発動コホート | 平均発動回数 | "
              "残存qty平均 | 残存qty中央値 | 追加資金p95(配分比) |",
              "|---|---|---|---|---|---|---|"]
        for name, p in s["policies"].items():
            top = p.get("topup_pct_of_allocated_p95")
            L.append(f"| {name} | {p['liquidation_rate_pct']}% | "
                     f"{p['acted_pct']}% | {p['mean_actions']} | "
                     f"{p['mean_remaining_qty_pct']}% | "
                     f"{p['median_remaining_qty_pct']}% | "
                     f"{str(top) + '%' if top is not None else '-'} |")
        L.append("")
    L += ["銘柄別 清算到達率（test、baseline → rebalance_early）: "
          + ", ".join(
              f"{s} {report['halves']['test']['per_symbol_liquidation_rate_pct']['baseline'][s]}%"
              f" → {report['halves']['test']['per_symbol_liquidation_rate_pct']['rebalance_early'][s]}%"
              for s in SYMBOLS),
          "", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        L.append(f"- {'✅' if report['criteria_checks'][key] else '❌'} {desc}")
    L += ["", "**判定: 政策の採否はそその承認事項（ライブFは今日不変、"
          "数値を添えて提案する）**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #17。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    root = Path(cfg["_project_root"])
    rep = run_cycle17(out_dir=root / "results",
                      db_path=root / "data" / "cvl.db",
                      premium_cache=root / "data" / "premium_cache")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
