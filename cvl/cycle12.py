"""Research cycle #12 (2026-12-15): B concurrent-position cap.

Motivation: on 2026-12-15 B (mean reversion, live-v2) closed 18 trades
for -328.69 in 24h, of which 8 stop_loss exits were -299.62. B holds
up to 5-6 simultaneous long positions across correlated symbols, so a
single market drop stops them all out together. Cycle #7 already
showed B has no demonstrated edge (live record = luck-concentrated);
this cycle does NOT try to make B profitable. It tests a pure risk
control: does capping simultaneous positions reduce the correlated
tail without making expectancy worse?

Pre-registered BEFORE running (fixed here, not adjusted after):
  * Exactly ONE variant: cap = 3 concurrent open positions across all
    series (6 symbols x 15m/1h). Entries that would exceed the cap
    are skipped; nothing else changes. Cap 3 chosen a priori as half
    the observed live maximum (5-6) and half the symbol count; no
    other cap values are tried in this cycle.
  * Method: identical baseline to cycle #7 (B live default_params,
    gate v2, 50/50 chronological split per series, fee 0.1%/side +
    slippage proxy, next-bar-open fills). The cap is applied as a
    chronological filter over the baseline trade stream: trades are
    accepted in entry_time order while fewer than `cap` accepted
    trades are still open (exit_time > entry_time). Per-trade PnL is
    unchanged (each series is sized off its own balance in the
    baseline engine), so this is a first-order portfolio overlay,
    not a full single-account re-simulation. Caveat recorded.
  * Adoption criteria (all four required, same level as cycle #7):
    (1) test net PnL improves vs baseline,
    (2) test expectancy per trade improves,
    (3) test trades >= 50% of baseline,
    (4) train expectancy per trade improves.
    Passing -> B live-v3, fresh 10,000 account, DD halt stays 10%,
    cap enforced in the runner via config. Failing -> live unchanged.
  * Descriptive (not criteria): worst rolling-24h realised loss by
    exit_time, and maximum concurrent positions, baseline vs capped.

Caveats: intraday history is short (15m from 2026-10, 1h from
2026-05); the test half overlaps the live period and was used in
STEP 2 / cycles #1-#3/#7. Comparative evidence, not proof.
Paper only; no order code.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest, split_series
from .config import db_path
from .strategies import MeanReversion

CAP = 3
DAY_MS = 86400 * 1000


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


def _run_half(series, cfg, strategy, params, half):
    trades = []
    for (symbol, interval), (train, test, _idx) in sorted(series.items()):
        candles = test if half == "test" else train
        res = run_backtest(candles, strategy, params, cfg, gate_version="v2")
        trades.extend(res["trades"])
    return trades


def apply_cap(trades: list[dict], cap: int) -> list[dict]:
    """Accept trades in entry order while < cap accepted are still open."""
    accepted: list[dict] = []
    for t in sorted(trades, key=lambda x: (x["entry_time"], x["symbol"],
                                           x["interval"])):
        open_now = sum(1 for a in accepted if a["exit_time"] > t["entry_time"])
        if open_now < cap:
            accepted.append(t)
    return accepted


def max_concurrent(trades: list[dict]) -> int:
    events = []
    for t in trades:
        events.append((t["entry_time"], 1))
        events.append((t["exit_time"], -1))
    # Exits before entries at the same timestamp (position closed first).
    events.sort(key=lambda e: (e[0], e[1]))
    cur = peak = 0
    for _ts, delta in events:
        cur += delta
        peak = max(peak, cur)
    return peak


def worst_24h_loss(trades: list[dict]) -> float:
    """Most negative sum of net_pnl for exits inside any 24h window."""
    exits = sorted((t["exit_time"], t["net_pnl"]) for t in trades)
    worst = 0.0
    total = 0.0
    left = 0
    for right, (ts, pnl) in enumerate(exits):
        total += pnl
        while exits[left][0] <= ts - DAY_MS:
            total -= exits[left][1]
            left += 1
        worst = min(worst, total)
    return round(worst, 2)


def _summarise(trades):
    pnls = [t["net_pnl"] for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    return {"trades": len(trades), "wins": wins,
            "win_rate": round(wins / len(trades), 4) if trades else 0.0,
            "net_pnl": round(sum(pnls), 2),
            "expectancy": round(sum(pnls) / len(trades), 2) if trades else 0.0,
            "max_concurrent": max_concurrent(trades),
            "worst_24h_realised": worst_24h_loss(trades)}


def run_cycle12(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = _load_series(conn, cfg, now_ms)
    b = MeanReversion()
    params = dict(b.default_params)

    base = {half: _run_half(series, cfg, b, params, half)
            for half in ("train", "test")}
    capped = {half: apply_cap(base[half], CAP) for half in ("train", "test")}
    baseline = {half: _summarise(base[half]) for half in ("train", "test")}
    capped_s = {half: _summarise(capped[half]) for half in ("train", "test")}

    checks = {
        "test_pnl_improves":
            capped_s["test"]["net_pnl"] > baseline["test"]["net_pnl"],
        "test_expectancy_improves":
            capped_s["test"]["expectancy"] > baseline["test"]["expectancy"],
        "test_trades_at_least_half":
            capped_s["test"]["trades"] >= 0.5 * baseline["test"]["trades"],
        "train_expectancy_improves":
            capped_s["train"]["expectancy"] > baseline["train"]["expectancy"],
    }
    verdict = {"checks": checks, "adopt": all(checks.values())}

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("B live default_params fixed; gate v2; 50/50 split; "
                   "fee 0.1%/side + slippage proxy; next-bar-open fills; "
                   f"single variant: concurrent-position cap={CAP} applied "
                   "as chronological filter over baseline trade stream"),
        "cap": CAP,
        "baseline": baseline,
        "capped": capped_s,
        "verdict": verdict,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle12.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle12.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | {c['max_concurrent']} | "
            f"{c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #12 検証結果（2026-12-15）: B同時建玉上限", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時建玉 | "
         "最悪24h実現損益 |",
         "|---|---|---|---|---|---|---|"]
    for half in ("train", "test"):
        L.append(_row(f"baseline {half}", report["baseline"][half]))
        L.append(_row(f"cap={report['cap']} {half}", report["capped"][half]))
    v = report["verdict"]
    L += ["", f"事前登録基準: {v['checks']}",
          f"採否: {'採用' if v['adopt'] else '不採用'}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle12(load_config(), "results"),
                     ensure_ascii=False, indent=2))
