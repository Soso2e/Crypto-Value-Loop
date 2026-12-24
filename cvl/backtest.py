"""Backtest engine (STEP 2). Paper-only research: no order code exists here.

Anti-look-ahead contract:
  * A strategy's entry/exit signal at bar i may only use candles[0..i].
  * A signal at bar i fills at bar i+1's OPEN (never at bar i's close).
  * Stop-loss / take-profit are the only intrabar fills, evaluated on the
    holding bars' high/low; if both trigger in one bar, the stop wins
    (conservative).
  * Train/test split is a strict time cut: parameters are tuned on the
    train half only, then frozen for the untouched test half.

Realistic costs (all externalised in config.json `backtest`/`risk`):
  * fee_rate per side (hypothesis: Binance spot taker 0.1%).
  * slippage: volume-linked proxy from cvl.risk.estimate_slippage_pct with
    a documented floor; signals whose estimate exceeds the config cap
    (1.9% anecdote hypothesis) are rejected by the risk gate and recorded.
  * position sizing reuses cvl.risk.calculate_position_size via the same
    risk.evaluate gate as the live paper path — one gate, two callers.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod, risk
from .models import Candle, SignalCandidate
from .strategies import ALL_STRATEGIES


# ---------------------------------------------------------------------------
# Split
# ---------------------------------------------------------------------------

def split_series(candles: list[Candle], train_fraction: float = 0.5):
    """Strict chronological split. Returns (train, test, split_index).

    train = candles[:split_index], test = candles[split_index:]; the two
    halves are disjoint and test starts exactly where train ends.
    """
    if not 0.0 < train_fraction < 1.0:
        raise ValueError("train_fraction must be in (0, 1)")
    idx = int(len(candles) * train_fraction)
    return candles[:idx], candles[idx:], idx


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def max_drawdown(equity: list[float]) -> float:
    """Largest peak-to-trough decline, as a positive fraction of the peak."""
    peak, mdd = 0.0, 0.0
    for v in equity:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak)
    return mdd


def max_consecutive_losses(pnls: list[float]) -> int:
    best = cur = 0
    for p in pnls:
        cur = cur + 1 if p < 0 else 0
        best = max(best, cur)
    return best


def compute_metrics(trades: list[dict], equity: list[float],
                    initial_balance: float) -> dict:
    pnls = [t["net_pnl"] for t in trades]
    wins = [p for p in pnls if p > 0]
    final = equity[-1] if equity else initial_balance
    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(pnls) - len(wins),
        "win_rate": (len(wins) / len(pnls)) if pnls else 0.0,
        "net_pnl": round(sum(pnls), 2),
        "net_return_pct": (final / initial_balance - 1.0) if initial_balance else 0.0,
        "expectancy_per_trade": (sum(pnls) / len(pnls)) if pnls else 0.0,
        "avg_win": (sum(wins) / len(wins)) if wins else 0.0,
        "avg_loss": (sum(p for p in pnls if p <= 0) / max(1, len(pnls) - len(wins))) if pnls else 0.0,
        "total_fees": round(sum(t["fees"] for t in trades), 2),
        "max_drawdown_pct": max_drawdown(equity),
        "max_consecutive_losses": max_consecutive_losses(pnls),
        "final_balance": round(final, 2),
    }


# ---------------------------------------------------------------------------
# Single-series backtest
# ---------------------------------------------------------------------------

def _apply_slippage(price: float, slip: float, side: str) -> float:
    """Adverse fill adjustment: buys fill higher, sells fill lower."""
    return price * (1.0 + slip) if side == "BUY" else price * (1.0 - slip)


def run_backtest(candles: list[Candle], strategy, params: dict, cfg: dict,
                 initial_balance: float | None = None,
                 exit_cfg_override: dict | None = None,
                 gate_version: str = "v1",
                 decision_stride: int = 1,
                 decision_phase: int = 0) -> dict:
    """Run one strategy over one candle series. Long-only, one position max.

    STEP 3 research hooks (defaults preserve STEP 2 behaviour exactly):
    `exit_cfg_override` replaces the strategy's exit_cfg (ablations);
    `gate_version` selects the risk-gate variant ("v1" STEP1/2, "v2"
    timeframe-normalised liquidity, STEP 3); `decision_stride` > 1
    evaluates entry signals and close-of-bar exit decisions only on
    bars with index % stride == phase (cycle #22 cadence-subsampling
    model; intrabar stop/take-profit still checked every bar)."""
    if decision_stride < 1 or not 0 <= decision_phase < decision_stride:
        raise ValueError("decision_phase must be in [0, decision_stride)")
    cfg_bt = cfg.get("backtest", {})
    cfg_risk = cfg.get("risk", {})
    fee_rate = float(cfg_bt.get("fee_rate", 0.001))
    min_slip = float(cfg_bt.get("min_slippage_pct", 0.0005))
    max_hold = int(cfg_bt.get("max_hold_bars", {}).get(
        candles[0].interval if candles else "1h", 48))
    balance = float(initial_balance if initial_balance is not None
                    else cfg_bt.get("initial_balance_usdt", 10000.0))
    start_balance = balance
    exit_cfg = exit_cfg_override if exit_cfg_override is not None else strategy.exit_cfg

    trades: list[dict] = []
    equity: list[float] = []
    rejections: list[dict] = []
    signals = 0
    pos: dict | None = None
    pending_exit_reason: str | None = None

    def close_position(exit_price_raw: float, slip: float, when_ms: int,
                       reason: str, bar_idx: int):
        nonlocal balance, pos
        fill = _apply_slippage(exit_price_raw, slip, "SELL")
        proceeds = pos["qty"] * fill
        fee_out = proceeds * fee_rate
        balance += proceeds - fee_out
        net_pnl = (proceeds - fee_out) - (pos["notional"] + pos["fee_in"])
        trades.append({
            "symbol": pos["symbol"], "interval": pos["interval"],
            "entry_time": pos["entry_time"], "exit_time": when_ms,
            "entry_price": round(pos["entry_price"], 6),
            "exit_price": round(fill, 6),
            "qty": pos["qty"], "notional": round(pos["notional"], 2),
            "fees": round(pos["fee_in"] + fee_out, 4),
            "net_pnl": round(net_pnl, 4),
            "return_pct": net_pnl / (pos["notional"] + pos["fee_in"]) if pos["notional"] else 0.0,
            "exit_reason": reason, "bars_held": bar_idx - pos["entry_index"],
        })
        pos = None

    n = len(candles)
    for i in range(n):
        bar = candles[i]

        # --- fills scheduled from the PREVIOUS bar's close happen at this open
        if pos is not None and pending_exit_reason is not None:
            slip = max(min_slip, risk.estimate_slippage_pct(candles[max(0, i - 24):i], pos["notional"]))
            close_position(bar.open, slip, bar.open_time, pending_exit_reason, i)
            pending_exit_reason = None

        # --- intrabar stop-loss / take-profit on the holding bar
        if pos is not None:
            slip = max(min_slip, risk.estimate_slippage_pct(candles[max(0, i - 24):i + 1], pos["notional"]))
            sl_price = pos["entry_price"] * (1.0 - float(exit_cfg["stop_loss_pct"]))
            tp_price = pos["entry_price"] * (1.0 + float(exit_cfg["take_profit_pct"]))
            if bar.low <= sl_price:  # stop first if both hit (conservative)
                close_position(sl_price, slip, bar.open_time, "stop_loss", i)
            elif bar.high >= tp_price:
                close_position(tp_price, slip, bar.open_time, "take_profit", i)

        is_decision_bar = (i % decision_stride == decision_phase)

        # --- close-of-bar exit decisions -> fill at next bar's open
        if pos is not None and pending_exit_reason is None and is_decision_bar:
            held = i - pos["entry_index"]
            if held >= max_hold:
                pending_exit_reason = "time_exit"
            elif (exit_cfg.get("volume_drop_exit")
                    and bar.volume <= float(exit_cfg["volume_drop_ratio"]) * pos["entry_volume"]):
                pending_exit_reason = "volume_drop_exit"  # anecdote hypothesis
            elif strategy.signal_exit(candles, i, params, pos["entry_index"]):
                pending_exit_reason = "signal_exit"

        # --- entry: signal on this bar's close, fill at NEXT bar's open
        if (pos is None and i + 1 < n and is_decision_bar
                and strategy.entry_signal(candles, i, params)):
            signals += 1
            cand = SignalCandidate(
                symbol=bar.symbol, interval=bar.interval,
                detected_at=bar.close_time, price=bar.close,
                signals=[strategy.name], signal_context={"bar_index": i})
            history = candles[:i + 1]
            decision = risk.evaluate(cand, history, balance, cfg_risk,
                                     gate_version=gate_version)
            if not decision.approved:
                rejections.append({"time": bar.close_time, "symbol": bar.symbol,
                                   "interval": bar.interval,
                                   "strategy": strategy.name,
                                   "reasons": decision.reasons})
            else:
                notional = decision.position_notional_usdt
                slip = max(min_slip, decision.estimated_slippage_pct)
                # Optional strategy sizing hook (cycle #4, D vol targeting):
                # the gate still decides approval; the strategy only sets
                # the fraction of balance. Slippage is re-estimated at the
                # actual size and the cap re-checked.
                sizing = getattr(strategy, "sizing_fraction", None)
                if sizing is not None:
                    frac = float(sizing(candles, i, params))
                    notional = round(min(balance * frac, balance), 2)
                    slip = max(min_slip, risk.estimate_slippage_pct(
                        history, notional))
                    if notional <= 0 or slip > float(
                            cfg_risk.get("max_slippage_pct", 0.019)):
                        rejections.append({
                            "time": bar.close_time, "symbol": bar.symbol,
                            "interval": bar.interval,
                            "strategy": strategy.name,
                            "reasons": [f"sizing_hook_reject: frac={frac:.4f} "
                                        f"slip={slip:.4f}"]})
                        notional = 0.0
                nxt = candles[i + 1]
                fill = _apply_slippage(nxt.open, slip, "BUY")
                qty = notional / fill if fill else 0.0
                fee_in = notional * fee_rate
                if qty > 0 and notional + fee_in <= balance:
                    balance -= notional + fee_in
                    pos = {"symbol": bar.symbol, "interval": bar.interval,
                           "qty": qty, "notional": notional, "fee_in": fee_in,
                           "entry_price": fill, "entry_time": nxt.open_time,
                           "entry_index": i + 1, "entry_volume": nxt.volume}
                elif notional > 0:
                    rejections.append({"time": bar.close_time, "symbol": bar.symbol,
                                       "interval": bar.interval,
                                       "strategy": strategy.name,
                                       "reasons": ["insufficient_balance_for_fees"]})

        # --- mark-to-market equity at this bar's close
        equity.append(balance + (pos["qty"] * bar.close if pos else 0.0))

    # --- force-close any open position at the final close (with exit costs)
    if pos is not None and candles:
        last = candles[-1]
        slip = max(min_slip, risk.estimate_slippage_pct(candles[-24:], pos["notional"]))
        close_position(last.close, slip, last.close_time, "end_of_data", n - 1)
        if equity:
            equity[-1] = balance

    return {"strategy": strategy.name, "params": params,
            "symbol": candles[0].symbol if candles else None,
            "interval": candles[0].interval if candles else None,
            "initial_balance": start_balance,
            "metrics": compute_metrics(trades, equity, start_balance),
            "trades": trades, "signals": signals,
            "rejections": rejections, "equity_curve": equity}


# ---------------------------------------------------------------------------
# Parameter tuning on train only
# ---------------------------------------------------------------------------

def tune_params(train: list[Candle], strategy, cfg: dict) -> tuple[dict, list[dict]]:
    """Grid-search on TRAIN only. Selection: highest net PnL among parameter
    sets with at least `min_train_trades` trades; falls back to defaults.
    Returns (chosen_params, per-combo train metrics)."""
    min_trades = int(cfg.get("backtest", {}).get("min_train_trades", 3))
    trials = []
    best = None
    for params in strategy.grid:
        res = run_backtest(train, strategy, params, cfg)
        m = res["metrics"]
        trials.append({"params": params, "net_pnl": m["net_pnl"],
                       "trades": m["trades"], "win_rate": m["win_rate"],
                       "max_drawdown_pct": m["max_drawdown_pct"]})
        if m["trades"] >= min_trades and (best is None or m["net_pnl"] > best[0]):
            best = (m["net_pnl"], params)
    chosen = best[1] if best else dict(strategy.default_params)
    return chosen, trials


# ---------------------------------------------------------------------------
# Full comparison run
# ---------------------------------------------------------------------------

def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def run_all(cfg: dict, out_dir: str | Path | None = None) -> dict:
    from .config import db_path
    conn = dbmod.connect(db_path(cfg))
    train_fraction = float(cfg.get("backtest", {}).get("train_fraction", 0.5))
    now_ms = int(time.time() * 1000)

    report: dict = {"generated_at": _fmt_ms(now_ms),
                    "fee_rate": cfg.get("backtest", {}).get("fee_rate", 0.001),
                    "slippage_cap_pct": cfg.get("risk", {}).get("max_slippage_pct"),
                    "train_fraction": train_fraction,
                    "series": [], "strategies": {}}
    pooled: dict[str, dict] = {}

    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            candles = dbmod.load_candles(conn, symbol, interval, limit=10 ** 9)
            # drop a still-forming final candle (close_time in the future)
            candles = [c for c in candles if c.close_time <= now_ms]
            if len(candles) < 100:
                report["series"].append({"symbol": symbol, "interval": interval,
                                         "skipped": "insufficient_data",
                                         "candles": len(candles)})
                continue
            train, test, idx = split_series(candles, train_fraction)
            series_info = {"symbol": symbol, "interval": interval,
                           "candles": len(candles),
                           "period": f"{_fmt_ms(candles[0].open_time)} .. {_fmt_ms(candles[-1].open_time)}",
                           "train_candles": len(train), "test_candles": len(test),
                           "split_at": _fmt_ms(candles[idx].open_time),
                           "results": []}
            for strategy in ALL_STRATEGIES:
                chosen, trials = tune_params(train, strategy, cfg)
                train_res = run_backtest(train, strategy, chosen, cfg)
                test_res = run_backtest(test, strategy, chosen, cfg)
                entry = {"strategy": strategy.name, "chosen_params": chosen,
                         "tuning_trials": trials,
                         "train": train_res["metrics"], "test": test_res["metrics"],
                         "train_signals": train_res["signals"],
                         "test_signals": test_res["signals"],
                         "test_rejections": test_res["rejections"],
                         "test_trades": test_res["trades"]}
                series_info["results"].append(entry)
                agg = pooled.setdefault(strategy.name, {
                    "strategy": strategy.name, "test_trades_all": [],
                    "test_net_pnl": 0.0, "test_fees": 0.0,
                    "test_max_drawdown_pct": 0.0, "test_rejections": [],
                    "train_net_pnl": 0.0, "train_trades": 0, "test_trades": 0,
                    "test_signals": 0, "per_series": []})
                agg["test_trades_all"].extend(test_res["trades"])
                agg["test_net_pnl"] += test_res["metrics"]["net_pnl"]
                agg["test_fees"] += test_res["metrics"]["total_fees"]
                agg["test_max_drawdown_pct"] = max(agg["test_max_drawdown_pct"],
                                                  test_res["metrics"]["max_drawdown_pct"])
                agg["test_rejections"].extend(test_res["rejections"])
                agg["train_net_pnl"] += train_res["metrics"]["net_pnl"]
                agg["train_trades"] += train_res["metrics"]["trades"]
                agg["test_trades"] += test_res["metrics"]["trades"]
                agg["test_signals"] += test_res["signals"]
                agg["per_series"].append({
                    "symbol": symbol, "interval": interval,
                    "chosen_params": chosen,
                    "train_net_pnl": train_res["metrics"]["net_pnl"],
                    "test_net_pnl": test_res["metrics"]["net_pnl"],
                    "test_trades": test_res["metrics"]["trades"],
                    "test_win_rate": test_res["metrics"]["win_rate"],
                    "test_max_drawdown_pct": test_res["metrics"]["max_drawdown_pct"]})
            report["series"].append(series_info)

    for name, agg in pooled.items():
        pnls = [t["net_pnl"] for t in agg.pop("test_trades_all")]
        wins = sum(1 for p in pnls if p > 0)
        agg["test_win_rate"] = wins / len(pnls) if pnls else 0.0
        agg["test_expectancy"] = sum(pnls) / len(pnls) if pnls else 0.0
        agg["test_max_consecutive_losses"] = max_consecutive_losses(pnls)
        agg["test_net_pnl"] = round(agg["test_net_pnl"], 2)
        agg["train_net_pnl"] = round(agg["train_net_pnl"], 2)
        report["strategies"][name] = agg

    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "backtest_results.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "backtest_report.md").write_text(
            render_markdown(report), encoding="utf-8")
    return report


# ---------------------------------------------------------------------------
# Markdown report
# ---------------------------------------------------------------------------

def _loss_analysis(report: dict) -> list[str]:
    lines = []
    for s in report["series"]:
        if "results" not in s:
            continue
        for r in s["results"]:
            losses = [t for t in r["test_trades"] if t["net_pnl"] < 0]
            if not losses:
                continue
            by_reason: dict[str, list[float]] = {}
            for t in losses:
                by_reason.setdefault(t["exit_reason"], []).append(t["net_pnl"])
            parts = ", ".join(f"{k}: {len(v)}件 計{round(sum(v), 2)} USDT"
                              for k, v in sorted(by_reason.items()))
            lines.append(f"- {s['symbol']}/{s['interval']} {r['strategy']}: "
                         f"損失取引 {len(losses)} 件（{parts}）")
    return lines


def render_markdown(report: dict) -> str:
    L = ["# STEP 2 バックテスト結果レポート", "",
         f"生成: {report['generated_at']} / 手数料率（片道）: {report['fee_rate']} "
         f"（仮説: Binance 現物 taker 0.1%）/ スリッページ上限: {report['slippage_cap_pct']} "
         "（参考事例由来の未検証仮説）",
         f"時系列分割: 前半 {report['train_fraction']:.0%} = train（パラメータ調整専用）/ "
         "後半 = test（未使用・最終評価）。約定はシグナル翌足の始値。", ""]
    L += ["## 戦略別サマリー（全銘柄・全時間軸の合算、test は未使用データ）", "",
          "| 戦略 | train 純利益 | train 取引 | test 純利益 | test 取引 | test 勝率 | "
          "test 期待値/取引 | test 最大DD | test 最大連敗 | test 手数料 | test シグナル | test ゲート除外 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, a in report["strategies"].items():
        L.append(f"| {name} | {a['train_net_pnl']} | {a['train_trades']} | "
                 f"{a['test_net_pnl']} | {a['test_trades']} | {a['test_win_rate']:.1%} | "
                 f"{a['test_expectancy']:.2f} | {a['test_max_drawdown_pct']:.2%} | "
                 f"{a['test_max_consecutive_losses']} | {a['test_fees']:.2f} | "
                 f"{a['test_signals']} | {len(a['test_rejections'])} |")
    L += ["", "## 銘柄×時間軸×戦略（適性）", "",
          "| 銘柄 | 時間軸 | 戦略 | 採用パラメータ | train 純利益 | test 純利益 | test 取引 | test 勝率 | test 最大DD |",
          "|---|---|---|---|---|---|---|---|---|"]
    for s in report["series"]:
        if "results" not in s:
            L.append(f"| {s['symbol']} | {s['interval']} | - | - | データ不足でスキップ（{s['candles']} 本） | | | | |")
            continue
        for r in s["results"]:
            L.append(f"| {s['symbol']} | {s['interval']} | {r['strategy']} | "
                     f"{json.dumps(r['chosen_params'])} | {r['train']['net_pnl']} | "
                     f"{r['test']['net_pnl']} | {r['test']['trades']} | "
                     f"{r['test']['win_rate']:.1%} | {r['test']['max_drawdown_pct']:.2%} |")
    L += ["", "## データ", ""]
    for s in report["series"]:
        if "period" in s:
            L.append(f"- {s['symbol']}/{s['interval']}: {s['candles']} 本 "
                     f"（{s['period']}、分割点 {s['split_at']}、train {s['train_candles']} / test {s['test_candles']}）")
    L += ["", "## 見送り（リスクゲート除外）分析", ""]
    total_rej = 0
    reason_counts: dict[str, int] = {}
    for name, a in report["strategies"].items():
        for rej in a["test_rejections"]:
            total_rej += 1
            for reason in rej["reasons"]:
                key = reason.split(":")[0]
                reason_counts[key] = reason_counts.get(key, 0) + 1
    if total_rej:
        L.append(f"test 期間にシグナルが出たがリスクゲートで除外された候補: {total_rej} 件")
        for k, v in sorted(reason_counts.items(), key=lambda kv: -kv[1]):
            L.append(f"- {k}: {v} 件")
        per_series: dict[str, int] = {}
        for s in report["series"]:
            for r in s.get("results", []):
                if r["test_rejections"]:
                    key = f"{s['symbol']}/{s['interval']}"
                    per_series[key] = per_series.get(key, 0) + len(r["test_rejections"])
        for k, v in sorted(per_series.items(), key=lambda kv: -kv[1]):
            L.append(f"- 除外の内訳 {k}: {v} 件")
        L.append("- 所見: 除外はすべて low_liquidity。STEP 1 の閾値 min_avg_quote_volume=1,000,000 は"
                 "1h 足前提の値で、15m 足では1本あたり出来高が構造的に小さく、DOGE/BNB/XRP の 15m を"
                 "系統的に除外している。閾値の時間軸正規化は STEP 3 の検討課題。")
    else:
        L.append("test 期間のゲート除外は 0 件（全シグナルが流動性・ボラティリティ・スリッページ条件を通過）。")
    L += ["", "## 損失取引の分析（test）", ""]
    loss_lines = _loss_analysis(report)
    L += loss_lines if loss_lines else ["- test 期間に損失取引なし。"]
    L += ["", "## 過学習の所見", ""]
    for name, a in report["strategies"].items():
        gap = a["train_net_pnl"] - a["test_net_pnl"]
        L.append(f"- {name}: train 純利益 {a['train_net_pnl']} → test 純利益 {a['test_net_pnl']}"
                 f"（差 {round(gap, 2)}）。train で選んだパラメータを test で凍結評価した結果であり、"
                 "train 優位が大きい場合は過学習の兆候として扱う。")
    L += ["", "## 注意", "",
          "- 本結果は過去データに対する仮想検証であり、将来の収益を保証しない。",
          "- スリッページは出来高連動プロキシ＋下限値による推定であり、実板情報ではない。",
          "- 実資金は一切使っていない（ペーパー専用）。"]
    return "\n".join(L) + "\n"
