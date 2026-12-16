"""Research cycle #5 (2026-12-12): D portfolio gross-exposure cap.

Motivation (cycle #4's stated next question #2, docs/prior_research.md
#8): the six symbols are highly correlated (BTC-ETH daily correlation
>0.7, worse in crashes), so six simultaneous D longs are effectively
one beta, not diversification. Cycle #4 validated D per symbol on
separate 10,000 USDT accounts (pooled 60,000); the LIVE account is a
single 10,000 USDT where each entry sizes at up to 25% of remaining
cash, so gross exposure can reach ~82% of equity (1 - 0.75**6) when
all six trigger together. At typical crypto annualised vol (~70%),
82% gross implies ~57% portfolio vol -- well above D's own 40%
volatility target. A 60% gross cap is derived from that target
(0.40 / 0.70 ~= 0.57, rounded to 0.60), fixed BEFORE any result is
seen; it is not tuned on data.

Hypothesis: capping D's aggregate gross exposure at 60% of equity
(new entries shrink to the remaining room; skipped if room < 1% of
equity) reduces portfolio max drawdown materially while retaining
most of the net PnL, in a single-account portfolio backtest that
replicates live sizing (sequential symbol order as in config,
fraction of remaining cash, gate v2, fee 0.1%/side, slippage proxy
with 5bp floor).

Method: daily bars, COMMON period where all six symbols exist
(SOL is shortest, from 2020-08-11), chronological 50/50 train/test
split, each half a fresh single 10,000 USDT account starting cold
(28-day warmup inside the half, as in prior cycles). Signals at the
daily close fill at the next day's open (entries and signal exits);
the 20% catastrophe stop fills intrabar. This differs from cycle
#4's pooled per-symbol convention by design: it measures the live
account shape, not six independent accounts.

PRE-REGISTERED ADOPTION CRITERIA (fixed before running; ALL required
to adopt the cap live under a new label live-d2 -- D is currently
flat with zero trades, so no position is orphaned):
  1. test max drawdown at least 3pp lower than the no-cap base
  2. test net PnL retains >= 70% of base test net PnL if base > 0
     (if base <= 0, cap test net PnL must be >= base)
  3. train max drawdown not worse than base by more than 1pp
     (direction consistency across halves)
  4. test trades >= 30 and >= 80% of base test trades
     (the cap must shrink size, not stop trading)
If any criterion fails, the cap is NOT adopted and live D stays
live-d1 unchanged. One cap value (60%) = one trial; no other cap
values are tried. Paper only; no order code exists here.
"""
from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod, risk
from .backtest import max_drawdown
from .config import db_path
from .models import SignalCandidate
from .strategies import DailyTrendMomentum

GROSS_CAP = 0.60
MIN_ROOM_FRACTION = 0.01  # skip entry if cap room < 1% of equity

CRITERIA = {
    "test_dd_improves_3pp": "test max DD >= 3pp lower than no-cap base",
    "test_pnl_retained_70pct": "test net PnL >= 70% of base (or >= base if base <= 0)",
    "train_dd_not_worse_1pp": "train max DD not worse than base by > 1pp",
    "test_trades_kept": "test trades >= 30 and >= 80% of base test trades",
}


def _fmt_ms(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def run_portfolio(series: dict, symbols: list, cfg: dict,
                  gross_cap: float | None = None,
                  initial_balance: float = 10000.0,
                  strat=None, params: dict | None = None,
                  fee_multiplier: float = 1.0,
                  warmup_days: int = 0,
                  include_equity_curve: bool = False,
                  entry_blocked=None) -> dict:
    """Single-account daily-trend backtest over aligned daily series.

    ``series`` maps symbol -> list[Candle], all the same length and
    aligned by index (common dates). ``gross_cap=None`` replicates
    current live behaviour (cash is the only limit). Defaults are
    strategy D exactly as cycle #5 ran it; cycle #6 passes strategy E
    (and a fee multiplier for cost sensitivity) through the same
    engine so the comparison is apples-to-apples.

    ``warmup_days`` (cycle #8): the first that many bars are signal
    history only -- no entries, exits or equity points -- so a
    long-lookback filter can be evaluated on a segment boundary
    without the cold-start handicap live trading would not have
    (live has full history). Default 0 preserves cycle #5/#6
    behaviour exactly.

    Drawdown taper (cycle #9): if ``params`` carries
    ``dd_taper_threshold`` > 0, a new entry decided at a close where
    mark-to-market equity is at least that fraction below the running
    equity peak (initial balance counts as the starting peak) is
    sized at ``dd_taper_factor`` (default 0.5) of its normal notional.
    Exits and signals are unchanged. Default threshold 0 = off, so
    earlier cycles reproduce exactly. ``include_equity_curve`` adds
    the raw daily equity curve to the result (cycle #9 DSR input);
    off by default so stored result files stay small.

    ``entry_blocked`` (cycle #13): optional callable
    (symbol, decision_bar) -> bool; when it returns True for a
    signalled entry, that entry is skipped that day (counted in
    ``entry_blocked``). Default None preserves earlier cycles.
    """
    cfg_bt = cfg.get("backtest", {})
    cfg_risk = cfg.get("risk", {})
    fee_rate = float(cfg_bt.get("fee_rate", 0.001)) * float(fee_multiplier)
    min_slip = float(cfg_bt.get("min_slippage_pct", 0.0005))
    max_slip = float(cfg_risk.get("max_slippage_pct", 0.019))
    max_hold = int(cfg_bt.get("max_hold_bars", {}).get("1d", 365))
    if strat is None:
        strat = DailyTrendMomentum()
    if params is None:
        params = dict(strat.default_params)
    stop_pct = float(strat.exit_cfg["stop_loss_pct"])

    n = len(series[symbols[0]]) if symbols else 0
    warmup = max(0, min(int(warmup_days), n))
    cash = float(initial_balance)
    positions: dict[str, dict] = {}   # symbol -> open position
    pending_entries: list[dict] = []  # decided at close i, fill open i+1
    pending_exits: dict[str, str] = {}
    trades: list[dict] = []
    equity_curve: list[float] = []
    gross_curve: list[float] = []
    concurrent: list[int] = []
    signals = rejections = cap_skips = cap_shrinks = 0
    taper_shrinks = 0
    entry_blocked_count = 0
    peak_equity = float(initial_balance)
    dd_taper_threshold = float(params.get("dd_taper_threshold", 0.0) or 0.0)
    dd_taper_factor = float(params.get("dd_taper_factor", 0.5))

    def equity_at(i: int) -> float:
        return cash + sum(p["qty"] * series[s][i].close
                          for s, p in positions.items())

    def gross_at(i: int) -> float:
        return sum(p["qty"] * series[s][i].close
                   for s, p in positions.items())

    def close_position(symbol: str, raw_price: float, slip: float,
                       when_ms: int, reason: str, bar_idx: int):
        nonlocal cash
        pos = positions.pop(symbol)
        fill = raw_price * (1.0 - slip)
        proceeds = pos["qty"] * fill
        fee_out = proceeds * fee_rate
        cash += proceeds - fee_out
        net_pnl = (proceeds - fee_out) - (pos["notional"] + pos["fee_in"])
        trades.append({
            "symbol": symbol, "entry_time": pos["entry_time"],
            "exit_time": when_ms, "notional": round(pos["notional"], 2),
            "fees": round(pos["fee_in"] + fee_out, 4),
            "net_pnl": round(net_pnl, 4), "exit_reason": reason,
            "bars_held": bar_idx - pos["entry_index"]})

    for i in range(n):
        if i < warmup:
            continue  # signal history only; trading starts at warmup
        # --- fills decided at previous close, at this open -----------
        for symbol, reason in list(pending_exits.items()):
            if symbol in positions:
                hist = series[symbol][max(0, i - 24):i]
                slip = max(min_slip, risk.estimate_slippage_pct(
                    hist, positions[symbol]["notional"]))
                close_position(symbol, series[symbol][i].open, slip,
                               series[symbol][i].open_time, reason, i)
        pending_exits.clear()
        for pend in pending_entries:
            symbol = pend["symbol"]
            if symbol in positions:
                continue
            bar = series[symbol][i]
            fill = bar.open * (1.0 + pend["slip"])
            qty = pend["notional"] / fill if fill else 0.0
            fee_in = pend["notional"] * fee_rate
            if qty <= 0 or pend["notional"] + fee_in > cash:
                rejections += 1
                continue
            cash -= pend["notional"] + fee_in
            positions[symbol] = {
                "qty": qty, "notional": pend["notional"], "fee_in": fee_in,
                "entry_price": fill, "entry_time": bar.open_time,
                "entry_index": i}
        pending_entries = []

        # --- intrabar catastrophe stop --------------------------------
        for symbol in list(positions):
            bar = series[symbol][i]
            sl_price = positions[symbol]["entry_price"] * (1.0 - stop_pct)
            if bar.low <= sl_price:
                hist = series[symbol][max(0, i - 24):i + 1]
                slip = max(min_slip, risk.estimate_slippage_pct(
                    hist, positions[symbol]["notional"]))
                close_position(symbol, sl_price, slip, bar.open_time,
                               "stop_loss", i)

        # --- close-of-bar decisions -----------------------------------
        if i + 1 < n:
            for symbol in symbols:
                if symbol in positions and symbol not in pending_exits:
                    held = i - positions[symbol]["entry_index"]
                    if held >= max_hold:
                        pending_exits[symbol] = "time_exit"
                    elif strat.signal_exit(series[symbol], i, params,
                                           positions[symbol]["entry_index"]):
                        pending_exits[symbol] = "signal_exit"
            # Entries in config symbol order, sizing off remaining cash
            # (live-faithful). Reserved notionals count toward the cap.
            reserved = 0.0
            cash_reserved = 0.0
            for symbol in symbols:
                if symbol in positions:
                    continue
                candles = series[symbol]
                if not strat.entry_signal(candles, i, params):
                    continue
                signals += 1
                if entry_blocked is not None and entry_blocked(
                        symbol, candles[i]):
                    entry_blocked_count += 1
                    continue
                bar = candles[i]
                cand = SignalCandidate(
                    symbol=symbol, interval="1d", detected_at=bar.close_time,
                    price=bar.close, signals=[strat.name],
                    signal_context={"bar_index": i})
                history = candles[:i + 1]
                decision = risk.evaluate(cand, history, cash - cash_reserved,
                                         cfg_risk, gate_version="v2")
                if not decision.approved:
                    rejections += 1
                    continue
                frac = float(strat.sizing_fraction(candles, i, params))
                notional = round(min((cash - cash_reserved) * frac,
                                     cash - cash_reserved), 2)
                if dd_taper_threshold > 0:
                    equity_now = equity_at(i)
                    peak_now = max(peak_equity, equity_now)
                    if (peak_now > 0 and (peak_now - equity_now) / peak_now
                            >= dd_taper_threshold):
                        notional = round(notional * dd_taper_factor, 2)
                        taper_shrinks += 1
                if gross_cap is not None:
                    equity = equity_at(i)
                    room = gross_cap * equity - gross_at(i) - reserved
                    if room < MIN_ROOM_FRACTION * equity:
                        cap_skips += 1
                        continue
                    if notional > room:
                        notional = round(room, 2)
                        cap_shrinks += 1
                slip = max(min_slip, risk.estimate_slippage_pct(
                    history, notional))
                if notional <= 0 or slip > max_slip:
                    rejections += 1
                    continue
                pending_entries.append({"symbol": symbol,
                                        "notional": notional, "slip": slip})
                reserved += notional
                cash_reserved += notional * (1.0 + fee_rate)

        equity = equity_at(i)
        peak_equity = max(peak_equity, equity)
        equity_curve.append(equity)
        gross_curve.append(gross_at(i) / equity if equity > 0 else 0.0)
        concurrent.append(len(positions))

    # --- force-close at final close ------------------------------------
    if positions and n:
        for symbol in list(positions):
            hist = series[symbol][-24:]
            slip = max(min_slip, risk.estimate_slippage_pct(
                hist, positions[symbol]["notional"]))
            close_position(symbol, series[symbol][-1].close, slip,
                           series[symbol][-1].close_time, "end_of_data", n - 1)
        if equity_curve:
            equity_curve[-1] = cash

    pnls = [t["net_pnl"] for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    per_symbol = {}
    for symbol in symbols:
        st = [t for t in trades if t["symbol"] == symbol]
        per_symbol[symbol] = {
            "net_pnl": round(sum(t["net_pnl"] for t in st), 2),
            "trades": len(st)}
    # Equity change per calendar year (descriptive robustness view).
    per_year = {}
    if equity_curve:
        prev_equity = float(initial_balance)
        prev_year = datetime.fromtimestamp(
            series[symbols[0]][warmup].open_time / 1000,
            tz=timezone.utc).year
        for j in range(len(equity_curve)):
            year = datetime.fromtimestamp(
                series[symbols[0]][warmup + j].open_time / 1000,
                tz=timezone.utc).year
            if year != prev_year:
                per_year[str(prev_year)] = round(
                    equity_curve[j - 1] - prev_equity, 2)
                prev_equity = equity_curve[j - 1]
                prev_year = year
        per_year[str(prev_year)] = round(equity_curve[-1] - prev_equity, 2)
    # Annualised Sharpe from daily equity returns (descriptive; flat
    # days count as 0-return days, as they would live).
    daily_rets = [(equity_curve[i] / equity_curve[i - 1] - 1.0)
                  for i in range(1, len(equity_curve))
                  if equity_curve[i - 1] > 0]
    sharpe = None
    if len(daily_rets) >= 2:
        sd = statistics.pstdev(daily_rets)
        if sd > 0:
            sharpe = round(statistics.mean(daily_rets) / sd
                           * (365.0 ** 0.5), 4)
    result = {
        "sharpe_ann": sharpe,
        "net_pnl": round(sum(pnls), 2),
        "trades": len(trades),
        "win_rate": round(wins / len(trades), 4) if trades else 0.0,
        "expectancy": round(sum(pnls) / len(trades), 2) if trades else 0.0,
        "fees": round(sum(t["fees"] for t in trades), 2),
        "max_drawdown_pct": round(max_drawdown(equity_curve), 4),
        "final_balance": round(equity_curve[-1], 2) if equity_curve else cash,
        "max_gross_pct": round(max(gross_curve), 4) if gross_curve else 0.0,
        "mean_gross_pct": round(statistics.mean(gross_curve), 4) if gross_curve else 0.0,
        "max_concurrent": max(concurrent) if concurrent else 0,
        "median_hold_days": (statistics.median(
            [t["bars_held"] for t in trades]) if trades else None),
        "signals": signals, "rejections": rejections,
        "cap_skips": cap_skips, "cap_shrinks": cap_shrinks,
        "taper_shrinks": taper_shrinks,
        "entry_blocked": entry_blocked_count,
        "per_symbol": per_symbol, "per_year_equity_change": per_year,
        "period": (f"{_fmt_ms(series[symbols[0]][warmup].open_time)}.."
                   f"{_fmt_ms(series[symbols[0]][-1].open_time)}"
                   if equity_curve else None),
        "days": len(equity_curve),
        "warmup_days": warmup,
    }
    if include_equity_curve:
        result["equity_curve"] = list(equity_curve)
    return result


def run_cycle5(cfg: dict, out_dir: str | Path | None = None) -> dict:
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
    split = int(len(common) * float(
        cfg.get("backtest", {}).get("train_fraction", 0.5)))
    halves = {
        "train": {s: series[s][:split] for s in symbols},
        "test": {s: series[s][split:] for s in symbols},
    }
    variants = {}
    for half in ("train", "test"):
        variants[f"base_no_cap_{half}"] = run_portfolio(
            halves[half], symbols, cfg, gross_cap=None)
        variants[f"cap60_{half}"] = run_portfolio(
            halves[half], symbols, cfg, gross_cap=GROSS_CAP)

    base_t, cap_t = variants["base_no_cap_test"], variants["cap60_test"]
    base_tr, cap_tr = variants["base_no_cap_train"], variants["cap60_train"]
    checks = {
        "test_dd_improves_3pp": (
            base_t["max_drawdown_pct"] - cap_t["max_drawdown_pct"] >= 0.03),
        "test_pnl_retained_70pct": (
            cap_t["net_pnl"] >= 0.70 * base_t["net_pnl"]
            if base_t["net_pnl"] > 0 else cap_t["net_pnl"] >= base_t["net_pnl"]),
        "train_dd_not_worse_1pp": (
            cap_tr["max_drawdown_pct"] <= base_tr["max_drawdown_pct"] + 0.01),
        "test_trades_kept": (
            cap_t["trades"] >= 30
            and cap_t["trades"] >= 0.80 * base_t["trades"]),
    }
    report = {
        "generated_at": datetime.fromtimestamp(
            now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "strategy": "D_daily_trend",
        "gross_cap": GROSS_CAP,
        "data": {"common_days": len(common),
                 "from": _fmt_ms(common[0]) if common else None,
                 "to": _fmt_ms(common[-1]) if common else None,
                 "split_at": _fmt_ms(common[split]) if split < len(common) else None},
        "method": ("daily bars, common period all 6 symbols, 50/50 "
                   "chronological split, SINGLE 10,000 USDT account "
                   "(live shape, not cycle #4 pooled), sequential symbol "
                   "order, sizing fraction of remaining cash, gate v2, "
                   "fee 0.1%/side, slippage proxy floor 5bp, signal at "
                   "close fills next open, 20% catastrophe stop"),
        "pre_registered_criteria": CRITERIA,
        "criteria_checks": checks,
        "adopt_cap_live": all(checks.values()),
        "trials": "1 hypothesis, 1 cap value (60%, derived from 40% vol "
                  "target / ~70% asset vol, fixed before running)",
        "variants": variants,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle5.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle5.md").write_text(render_markdown(report),
                                       encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #5 検証結果: 戦略D 合算エクスポージャ上限60%（2026-12-12）",
         "", f"生成: {report['generated_at']}",
         f"方法: {report['method']}",
         f"データ: 共通期間 {report['data']['common_days']} 日 "
         f"({report['data']['from']} .. {report['data']['to']}, "
         f"分割点 {report['data']['split_at']})",
         f"試行数: {report['trials']}", "",
         "## 結果（単一口座10,000 USDT）", "",
         "| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | "
         "最大DD | 最終残高 | 最大グロス | 平均グロス | 最大同時建玉 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, v in report["variants"].items():
        L.append(
            f"| {name} | {v['period']} | {v['net_pnl']} | {v['trades']} | "
            f"{v['win_rate']:.1%} | {v['expectancy']} | {v['fees']} | "
            f"{v['max_drawdown_pct']:.1%} | {v['final_balance']} | "
            f"{v['max_gross_pct']:.1%} | {v['mean_gross_pct']:.1%} | "
            f"{v['max_concurrent']} |")
    for name, v in report["variants"].items():
        L += ["", f"### {name} 銘柄別 / 年別エクイティ変化", "",
              ", ".join(f"{s} {d['net_pnl']} ({d['trades']}戦)"
                        for s, d in v["per_symbol"].items()),
              ", ".join(f"{y}: {d:+.2f}"
                        for y, d in v["per_year_equity_change"].items()),
              f"シグナル {v['signals']} / ゲート除外 {v['rejections']} / "
              f"cap見送り {v['cap_skips']} / cap縮小 {v['cap_shrinks']} / "
              f"保有中央値 {v['median_hold_days']} 日"]
    L += ["", "## 事前登録基準の判定", ""]
    for key, desc in report["pre_registered_criteria"].items():
        ok = report["criteria_checks"][key]
        L.append(f"- {'✅' if ok else '❌'} {desc}")
    L += ["", f"**判定: {'全基準通過 → cap採用可 (live-d2)' if report['adopt_cap_live'] else '基準未達 → cap採用しない (live-d1不変)'}**",
          "", "採否の最終記録は docs/research_cycle.md のサイクル #5。",
          "本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from .config import load_config
    cfg = load_config(None)
    out_dir = Path(cfg["_project_root"]) / "results"
    rep = run_cycle5(cfg, out_dir=out_dir)
    for name, v in rep["variants"].items():
        print(f"{name:22s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"maxGross={v['max_gross_pct']:.1%} final={v['final_balance']}")
    print("checks:", rep["criteria_checks"],
          "adopt_cap_live:", rep["adopt_cap_live"])
