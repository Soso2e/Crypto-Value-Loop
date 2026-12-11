"""Loss analysis (2026-12-11): why did the live paper strategies lose?

Decomposes closed paper positions (DB-measured only) into:
  * win rate / payoff ratio / expectancy, gross vs net of costs
  * fee + estimated slippage share; zero-cost counterfactual
  * holding time, symbol / interval / exit-reason breakdowns
  * post-entry forward returns vs a random-entry baseline
    (did the signal have predictive power at all?)
  * max favourable / adverse excursion during the hold (exit design)
  * market regime at entry (BTC trailing trend) vs outcome
  * live expectancy vs STEP 2 backtest-test expectancy (bp of notional)

Slippage is an estimate: entry fill vs signal-candle close, exit fill vs
the reference price the runner used (last closed candle close for
signal/time/volume exits, the stop/take-profit level otherwise).
Zero-cost PnL = net + fees + estimated slippage; it ignores that sizing
would have differed without costs, so it is an approximation.

Paper only; read-only against the DB. Run: python -m cvl.loss_analysis
"""
from __future__ import annotations

import json
import random
import statistics
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .config import db_path, load_config

FEE_RATE = 0.001
HORIZONS_H = (1, 4, 24)


def _fmt_ms(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _stats(pnls):
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    avg_win = statistics.mean(wins) if wins else 0.0
    avg_loss = statistics.mean(losses) if losses else 0.0
    return {
        "trades": len(pnls), "wins": len(wins),
        "win_rate": round(len(wins) / len(pnls), 4) if pnls else 0.0,
        "net_pnl": round(sum(pnls), 2),
        "expectancy": round(statistics.mean(pnls), 2) if pnls else 0.0,
        "avg_win": round(avg_win, 2), "avg_loss": round(avg_loss, 2),
        "payoff_ratio": round(avg_win / abs(avg_loss), 3) if avg_loss else None,
        "breakeven_win_rate": round(abs(avg_loss) / (avg_win + abs(avg_loss)), 4)
        if (avg_win + abs(avg_loss)) else None,
        "median_pnl": round(statistics.median(pnls), 2) if pnls else 0.0,
        "max_win": round(max(pnls), 2) if pnls else 0.0,
        "max_loss": round(min(pnls), 2) if pnls else 0.0,
        "pnl_stdev": round(statistics.pstdev(pnls), 2) if len(pnls) > 1 else 0.0,
        "expectancy_se": round(statistics.pstdev(pnls) / len(pnls) ** 0.5, 2)
        if len(pnls) > 1 else 0.0,
        "net_pnl_ex_max_win": round(sum(pnls) - max(pnls), 2) if pnls else 0.0,
    }


def _breakdown(rows, key):
    groups = {}
    for r in rows:
        groups.setdefault(r[key], []).append(r["net_pnl"])
    return {k: _stats(v) for k, v in sorted(groups.items())}


def analyse(cfg):
    conn = dbmod.connect(db_path(cfg))
    positions = [dict(r) for r in conn.execute(
        "SELECT * FROM paper_positions WHERE status='closed' ORDER BY exit_time")]
    open_positions = [dict(r) for r in conn.execute(
        "SELECT * FROM paper_positions WHERE status='open' ORDER BY id")]

    # candle series cache: (symbol, interval) -> (candles, {open_time: idx})
    series = {}
    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            candles = dbmod.load_candles(conn, symbol, interval, limit=10 ** 9)
            series[(symbol, interval)] = (
                candles, {c.open_time: i for i, c in enumerate(candles)})

    exit_cfg_by_strategy = {}
    from .strategies import ALL_STRATEGIES
    for s in ALL_STRATEGIES:
        exit_cfg_by_strategy[s.name] = s.exit_cfg

    for p in positions:
        candles, idx = series[(p["symbol"], p["interval"])]
        i = idx.get(p["entry_candle_time"])
        p["_entry_idx"] = i
        # fees: fee_in stored; fee_out = proceeds*fee, net = proceeds-fee_out-cost
        proceeds = (p["net_pnl"] + p["notional"] + p["fee_in"]) / (1 - FEE_RATE)
        p["fee_out"] = proceeds * FEE_RATE
        p["fees"] = p["fee_in"] + p["fee_out"]
        p["gross_pnl_before_fees"] = p["net_pnl"] + p["fees"]
        # estimated slippage cost vs reference prices
        slip_cost = None
        if i is not None:
            signal_close = candles[i].close
            entry_slip = p["qty"] * (p["entry_price"] - signal_close)
            ecfg = exit_cfg_by_strategy[p["strategy"]]
            if p["exit_reason"] == "stop_loss":
                ref = p["entry_price"] * (1 - ecfg["stop_loss_pct"])
            elif p["exit_reason"] == "take_profit":
                ref = p["entry_price"] * (1 + ecfg["take_profit_pct"])
            else:
                # last candle closed at or before exit_time
                ref = None
                for c in candles:
                    if c.close_time <= p["exit_time"]:
                        ref = c.close
                    else:
                        break
            if ref is not None:
                slip_cost = entry_slip + p["qty"] * (ref - p["exit_price"])
        p["est_slippage_cost"] = slip_cost
        p["zero_cost_pnl"] = (p["net_pnl"] + p["fees"] + slip_cost
                              if slip_cost is not None else None)
        p["hold_minutes"] = (p["exit_time"] - p["entry_time"]) / 60000.0
        p["return_on_notional_bp"] = p["net_pnl"] / p["notional"] * 10000
        # MFE / MAE during hold (signal candle .. exit candle)
        if i is not None:
            j = i
            while j + 1 < len(candles) and candles[j + 1].close_time <= p["exit_time"]:
                j += 1
            window = candles[i:j + 1]
            p["mfe_pct"] = max(c.high for c in window) / p["entry_price"] - 1
            p["mae_pct"] = min(c.low for c in window) / p["entry_price"] - 1
            p["_exit_idx"] = j

    # BTC regime at entry (1h): trailing 24h return sign, close vs SMA168
    btc, btc_idx = series[("BTCUSDT", "1h")]
    btc_closes = [c.close for c in btc]
    btc_times = [c.open_time for c in btc]

    def btc_regime(entry_candle_time):
        # last BTC 1h candle opened at or before the entry candle
        import bisect
        k = bisect.bisect_right(btc_times, entry_candle_time) - 1
        if k < 168:
            return None
        trail24 = btc_closes[k] / btc_closes[k - 24] - 1
        sma168 = statistics.mean(btc_closes[k - 167:k + 1])
        return {"btc_trail24h_pct": round(trail24 * 100, 3),
                "btc_above_sma168": btc_closes[k] > sma168}

    for p in positions:
        p["regime"] = btc_regime(p["entry_candle_time"])

    report = {"generated_at": _fmt_ms(int(positions[-1]["exit_time"]))
              if positions else None,
              "closed_positions": len(positions),
              "open_positions": [
                  {k: p[k] for k in ("strategy", "version", "symbol",
                                     "interval", "notional")}
                  for p in open_positions],
              "strategies": {}}

    keys = sorted({(p["strategy"], p["version"]) for p in positions})
    for strategy, version in keys:
        rows = [p for p in positions
                if p["strategy"] == strategy and p["version"] == version]
        pnls = [p["net_pnl"] for p in rows]
        s = _stats(pnls)
        fees = sum(p["fees"] for p in rows)
        slips = [p["est_slippage_cost"] for p in rows
                 if p["est_slippage_cost"] is not None]
        s.update({
            "avg_notional": round(statistics.mean(p["notional"] for p in rows), 2),
            "total_notional": round(sum(p["notional"] for p in rows), 2),
            "total_fees": round(fees, 2),
            "est_slippage_cost_total": round(sum(slips), 2),
            "gross_pnl_before_fees": round(sum(p["gross_pnl_before_fees"]
                                               for p in rows), 2),
            "zero_cost_pnl_est": round(sum(p["zero_cost_pnl"] for p in rows
                                           if p["zero_cost_pnl"] is not None), 2),
            "expectancy_bp_of_notional": round(
                statistics.mean(p["return_on_notional_bp"] for p in rows), 1),
            "cost_bp_per_trade": round(
                (fees + sum(slips)) / sum(p["notional"] for p in rows) * 10000, 1),
            "hold_minutes_median": round(
                statistics.median(p["hold_minutes"] for p in rows), 1),
            "hold_minutes_mean": round(
                statistics.mean(p["hold_minutes"] for p in rows), 1),
            "hold_minutes_median_wins": round(statistics.median(
                [p["hold_minutes"] for p in rows if p["net_pnl"] > 0]), 1)
            if any(p["net_pnl"] > 0 for p in rows) else None,
            "hold_minutes_median_losses": round(statistics.median(
                [p["hold_minutes"] for p in rows if p["net_pnl"] <= 0]), 1)
            if any(p["net_pnl"] <= 0 for p in rows) else None,
            "mfe_pct_median": round(statistics.median(
                [p["mfe_pct"] for p in rows if "mfe_pct" in p]) * 100, 3),
            "mae_pct_median": round(statistics.median(
                [p["mae_pct"] for p in rows if "mae_pct" in p]) * 100, 3),
            "by_symbol": _breakdown(rows, "symbol"),
            "by_interval": _breakdown(rows, "interval"),
            "by_exit_reason": _breakdown(rows, "exit_reason"),
        })
        # regime split
        for label, pred in (
                ("btc_trail24h_positive",
                 lambda r: r["regime"] and r["regime"]["btc_trail24h_pct"] > 0),
                ("btc_trail24h_negative",
                 lambda r: r["regime"] and r["regime"]["btc_trail24h_pct"] <= 0),
                ("btc_above_sma168",
                 lambda r: r["regime"] and r["regime"]["btc_above_sma168"]),
                ("btc_below_sma168",
                 lambda r: r["regime"] and not r["regime"]["btc_above_sma168"])):
            sub = [p["net_pnl"] for p in rows if pred(p)]
            s[label] = _stats(sub) if sub else None
        report["strategies"][f"{strategy}/{version}"] = s

    # --- forward returns vs random-entry baseline -------------------------
    live_start = min(p["entry_candle_time"] for p in positions)
    live_end = max(p["entry_candle_time"] for p in positions)
    rng = random.Random(20261211)
    report["forward_returns"] = {}
    for strategy, version in keys:
        rows = [p for p in positions
                if p["strategy"] == strategy and p["version"] == version
                and p["_entry_idx"] is not None]
        entry = {}
        for h in HORIZONS_H:
            fwd, pools = [], []
            for p in rows:
                candles, _ = series[(p["symbol"], p["interval"])]
                bars = h * 4 if p["interval"] == "15m" else h
                i = p["_entry_idx"]
                if i + bars < len(candles):
                    fwd.append(candles[i + bars].close / candles[i].close - 1)
                # random pool: same series, entry inside live window
                pool = [candles[j + bars].close / candles[j].close - 1
                        for j in range(len(candles) - bars)
                        if live_start <= candles[j].open_time <= live_end]
                pools.append(pool)
            if not fwd:
                continue
            actual_mean = statistics.mean(fwd)
            # bootstrap: one random draw per trade from its own series pool
            sim_means = []
            for _ in range(1000):
                draws = [rng.choice(pool) for pool in pools if pool]
                if draws:
                    sim_means.append(statistics.mean(draws))
            pct = (sum(1 for m in sim_means if m <= actual_mean)
                   / len(sim_means) * 100) if sim_means else None
            entry[f"+{h}h"] = {
                "n": len(fwd),
                "mean_pct": round(actual_mean * 100, 3),
                "median_pct": round(statistics.median(fwd) * 100, 3),
                "hit_rate": round(sum(1 for x in fwd if x > 0) / len(fwd), 3),
                "random_mean_pct": round(statistics.mean(sim_means) * 100, 3)
                if sim_means else None,
                "percentile_vs_random": round(pct, 1) if pct is not None else None,
            }
        report["forward_returns"][f"{strategy}/{version}"] = entry

    # --- market environment over the live window --------------------------
    import bisect
    k0 = bisect.bisect_left(btc_times, live_start)
    k1 = bisect.bisect_right(btc_times, live_end) - 1
    hourly_rets = [btc_closes[i] / btc_closes[i - 1] - 1
                   for i in range(max(1, k0), k1 + 1)]
    report["market_live_window"] = {
        "from": _fmt_ms(live_start), "to": _fmt_ms(live_end),
        "btc_return_pct": round((btc_closes[k1] / btc_closes[k0] - 1) * 100, 2),
        "btc_hourly_vol_pct": round(statistics.pstdev(hourly_rets) * 100, 3)
        if hourly_rets else None,
        "btc_max_drawdown_in_window_pct": round(
            _max_dd(btc_closes[k0:k1 + 1]) * 100, 2),
    }
    # per-symbol buy-and-hold over live window (1h)
    bh = {}
    for symbol in cfg["symbols"]:
        candles, _ = series[(symbol, "1h")]
        times = [c.open_time for c in candles]
        a = bisect.bisect_left(times, live_start)
        b = bisect.bisect_right(times, live_end) - 1
        if b > a:
            bh[symbol] = round((candles[b].close / candles[a].close - 1) * 100, 2)
    report["market_live_window"]["buy_and_hold_pct"] = bh

    # --- STEP 2 backtest test expectancy in bp (from results file) --------
    bt_path = Path(cfg["_project_root"]) / "results" / "backtest_results.json"
    if bt_path.exists():
        bt = json.loads(bt_path.read_text(encoding="utf-8"))
        pooled = {}
        for s in bt.get("series", []):
            for r in s.get("results", []):
                pooled.setdefault(r["strategy"], []).extend(r["test_trades"])
        report["backtest_step2_test"] = {
            name: {
                "trades": len(trades),
                "net_pnl": round(sum(t["net_pnl"] for t in trades), 2),
                "expectancy_bp_of_notional": round(statistics.mean(
                    [t["net_pnl"] / t["notional"] * 10000 for t in trades]), 1)
                if trades else None,
                "win_rate": round(
                    sum(1 for t in trades if t["net_pnl"] > 0) / len(trades), 4)
                if trades else None,
            } for name, trades in pooled.items()}
    return report


def _max_dd(values):
    peak, mdd = 0.0, 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak)
    return mdd


if __name__ == "__main__":
    cfg = load_config(None)
    report = analyse(cfg)
    out = Path(cfg["_project_root"]) / "results" / "loss_analysis.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"written to {out}")
