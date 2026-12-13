"""Research cycle #7 (2026-12-13): is B's live record luck or regime?

Motivation: B (mean reversion, live-v2) is 46 trades / 34 wins /
+104.97 live, but lost heavily in backtest (STEP 2 test -4,715.41 /
436 trades with per-series tuned params + gate v1; cycle #2/#3
live-default-params + gate v2 test about -7,395 / ~750 trades).
User approved (2026-12-13) a regime decomposition to tell luck from
a conditional edge.

Pre-registered BEFORE running (fixed here, not adjusted after):
  * Regime definition (observable at entry only): trailing 28-day
    close-to-close return on DAILY bars, using the last daily candle
    closed at or before the signal bar's close. Same 28d / +-1%
    thresholds as strategy D (cycle #4), chosen from prior research,
    not from B's results:
        up   : 28d return > +1%
        flat : -1% <= 28d return <= +1%
        down : 28d return < -1%
  * Hypothesis (theory-driven, long-only dip buying): B's losses
    concentrate in the down regime (buying dips inside a falling
    trend = catching falling knives); flat/up regimes are less bad
    or positive.
  * Concentration criterion: down regime has the worst expectancy
    of the three regimes in BOTH train and test halves, and its net
    PnL is negative in both. If this fails, conclude "no
    concentration" and do NOT build a filter.
  * Filter (only if concentration holds; exactly one): skip B
    entries whose regime is down. Nothing else changes.
  * Adoption criteria (same level as cycle #3, all four required):
    (1) test net PnL improves vs baseline, (2) test expectancy per
    trade improves, (3) test trades >= 50% of baseline,
    (4) train expectancy per trade improves.
    Passing -> B live-v3, fresh 10,000 account, DD halt stays 10%.
    Failing -> live unchanged.

Method: identical to cycle #2/#3 for B — live default_params fixed,
gate v2, 50/50 chronological split per series (6 symbols x 15m/1h),
fee 0.1%/side, slippage proxy + floor, next-bar-open fills.
Caveats: intraday history is short (15m from 2026-10, 1h from
2026-05), so train/test halves are weeks-to-months and the test half
overlaps the live period and was used in STEP 2 / cycles #1-#3.
This is comparative evidence, not proof. Paper only; no order code.
"""
from __future__ import annotations

import bisect
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest, split_series
from .config import db_path
from .strategies import MeanReversion

REGIME_LOOKBACK_DAYS = 28
REGIME_THRESHOLD = 0.01
INTERVAL_MS = {"15m": 15 * 60 * 1000, "1h": 60 * 60 * 1000, "1d": 86400 * 1000}


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


class DailyRegime:
    """28d trailing-return regime from daily candles, point-in-time."""

    def __init__(self, daily_by_symbol: dict[str, list]):
        self._data = {}
        for symbol, candles in daily_by_symbol.items():
            candles = sorted(candles, key=lambda c: c.close_time)
            self._data[symbol] = ([c.close_time for c in candles],
                                  [c.close for c in candles])

    def regime_at(self, symbol: str, at_ms: int) -> str:
        """Regime using only daily candles closed at or before at_ms."""
        entry = self._data.get(symbol)
        if not entry:
            return "unknown"
        close_times, closes = entry
        idx = bisect.bisect_right(close_times, at_ms) - 1
        if idx < REGIME_LOOKBACK_DAYS or closes[idx - REGIME_LOOKBACK_DAYS] <= 0:
            return "unknown"
        r = closes[idx] / closes[idx - REGIME_LOOKBACK_DAYS] - 1.0
        if r > REGIME_THRESHOLD:
            return "up"
        if r < -REGIME_THRESHOLD:
            return "down"
        return "flat"


class MeanReversionNoDownRegime(MeanReversion):
    """B with the single cycle-#7 filter: no entries in down regime."""

    def __init__(self, regime: DailyRegime):
        self._regime = regime

    def entry_signal(self, candles, i, params) -> bool:
        if not super().entry_signal(candles, i, params):
            return False
        bar = candles[i]
        return self._regime.regime_at(bar.symbol, bar.close_time) != "down"


def _load(conn, cfg, now_ms):
    series = {}
    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            candles = dbmod.load_candles(conn, symbol, interval, limit=10 ** 9)
            candles = [c for c in candles if c.close_time <= now_ms]
            if len(candles) >= 100:
                series[(symbol, interval)] = split_series(
                    candles, float(cfg.get("backtest", {}).get(
                        "train_fraction", 0.5)))
    daily = {}
    for symbol in cfg["symbols"]:
        candles = dbmod.load_candles(conn, symbol, "1d", limit=10 ** 9)
        daily[symbol] = [c for c in candles if c.close_time <= now_ms]
    return series, DailyRegime(daily)


def _run_half(series, cfg, strategy, params, half):
    trades = []
    for (symbol, interval), (train, test, _idx) in sorted(series.items()):
        candles = test if half == "test" else train
        res = run_backtest(candles, strategy, params, cfg, gate_version="v2")
        trades.extend(res["trades"])
    return trades


def _summarise(trades):
    pnls = [t["net_pnl"] for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    return {"trades": len(trades), "wins": wins,
            "win_rate": round(wins / len(trades), 4) if trades else 0.0,
            "net_pnl": round(sum(pnls), 2),
            "expectancy": round(sum(pnls) / len(trades), 2) if trades else 0.0}


def _decompose(trades, regime: DailyRegime):
    by = {}
    for t in trades:
        signal_ms = t["entry_time"] - INTERVAL_MS[t["interval"]]
        label = regime.regime_at(t["symbol"], signal_ms)
        by.setdefault(label, []).append(t)
    return {label: _summarise(ts) for label, ts in sorted(by.items())}


def run_cycle7(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series, regime = _load(conn, cfg, now_ms)
    b = MeanReversion()
    params = dict(b.default_params)

    base = {half: _run_half(series, cfg, b, params, half)
            for half in ("train", "test")}
    decomposition = {half: _decompose(base[half], regime)
                     for half in ("train", "test")}
    decomposition["combined"] = _decompose(base["train"] + base["test"], regime)
    baseline = {half: _summarise(base[half]) for half in ("train", "test")}

    # Live B trades by regime (descriptive only; entry_time from DB).
    live_rows = conn.execute(
        "SELECT symbol, interval, entry_time, net_pnl FROM paper_positions "
        "WHERE strategy='B_mean_reversion' AND status='closed'").fetchall()
    live_trades = [{"symbol": r[0], "interval": r[1], "entry_time": r[2],
                    "net_pnl": r[3]} for r in live_rows]
    live_by_regime = _decompose(live_trades, regime)

    def worst_regime(half):
        cells = {k: v for k, v in decomposition[half].items()
                 if k in ("up", "flat", "down") and v["trades"] > 0}
        if len(cells) < 3:
            return None
        return min(cells, key=lambda k: cells[k]["expectancy"])

    concentration = bool(
        worst_regime("train") == "down" and worst_regime("test") == "down"
        and decomposition["train"].get("down", {}).get("net_pnl", 0) < 0
        and decomposition["test"].get("down", {}).get("net_pnl", 0) < 0)

    filtered = None
    verdict = None
    if concentration:
        fb = MeanReversionNoDownRegime(regime)
        f_trades = {half: _run_half(series, cfg, fb, params, half)
                    for half in ("train", "test")}
        filtered = {half: _summarise(f_trades[half])
                    for half in ("train", "test")}
        checks = {
            "test_pnl_improves":
                filtered["test"]["net_pnl"] > baseline["test"]["net_pnl"],
            "test_expectancy_improves":
                filtered["test"]["expectancy"] > baseline["test"]["expectancy"],
            "test_trades_at_least_half":
                filtered["test"]["trades"] >= 0.5 * baseline["test"]["trades"],
            "train_expectancy_improves":
                filtered["train"]["expectancy"] > baseline["train"]["expectancy"],
        }
        verdict = {"checks": checks, "adopt": all(checks.values())}

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("B live default_params fixed; gate v2; 50/50 split; "
                   "fee 0.1%/side + slippage proxy; next-bar-open fills; "
                   "regime = daily 28d trailing return at signal time "
                   "(up >+1%, down <-1%, else flat)"),
        "baseline": baseline,
        "decomposition": decomposition,
        "live_b_by_regime": live_by_regime,
        "concentration_in_down_regime": concentration,
        "filtered_no_down": filtered,
        "verdict": verdict,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle7.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle7.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def _table(title, cells):
    L = [f"### {title}", "",
         "| 局面 | 取引 | 勝ち | 勝率 | 純利益 | 1取引あたり |",
         "|---|---|---|---|---|---|"]
    for label in ("up", "flat", "down", "unknown"):
        if label in cells:
            c = cells[label]
            L.append(f"| {label} | {c['trades']} | {c['wins']} | "
                     f"{c['win_rate']:.1%} | {c['net_pnl']} | "
                     f"{c['expectancy']} |")
    return L + [""]


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #7 検証結果（2026-12-13）: Bの局面別分解", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         "## ベースライン（現行B、フィルターなし）", "",
         "| 半分 | 取引 | 勝率 | 純利益 | 1取引あたり |",
         "|---|---|---|---|---|"]
    for half in ("train", "test"):
        c = report["baseline"][half]
        L.append(f"| {half} | {c['trades']} | {c['win_rate']:.1%} | "
                 f"{c['net_pnl']} | {c['expectancy']} |")
    L += ["", "## 局面別分解（バックテスト）", ""]
    L += _table("train", report["decomposition"]["train"])
    L += _table("test", report["decomposition"]["test"])
    L += _table("train+test", report["decomposition"]["combined"])
    L += ["## ライブB決済済みの局面別（記述のみ）", ""]
    L += _table("live-v2", report["live_b_by_regime"])
    L += [f"down局面への負け集中（事前登録基準）: "
          f"{'あり' if report['concentration_in_down_regime'] else 'なし'}",
          ""]
    if report["filtered_no_down"]:
        L += ["## フィルター検証（down局面で建玉しない）", "",
              "| 半分 | 取引 | 勝率 | 純利益 | 1取引あたり |",
              "|---|---|---|---|---|"]
        for half in ("train", "test"):
            c = report["filtered_no_down"][half]
            L.append(f"| {half} | {c['trades']} | {c['win_rate']:.1%} | "
                     f"{c['net_pnl']} | {c['expectancy']} |")
        L += ["", "事前登録基準の判定:"]
        for k, v in report["verdict"]["checks"].items():
            L.append(f"- {k}: {'通過' if v else '不通過'}")
        L.append(f"- 総合: {'採用' if report['verdict']['adopt'] else '不採用'}")
        L.append("")
    L += ["採否の最終判断は docs/research_cycle.md のサイクル #7 に記録する。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"
