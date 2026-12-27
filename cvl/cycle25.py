"""Research cycle #25 (2026-12-27): B same-symbol dedup under a
calendar-aligned split + B liquidity-gate counterfactual.

Live observation (DB, 2026-12-27 ~13:02 UTC, trailing 24h, cycle
1564, cvl-runner active): A live-v4 2 entries / 2 exits (2 wins,
+2.27, both volume_drop_exit), equity 9,958.58 (cum 17, 7 wins,
-41.42). B live-v2 3 entries / 4 exits (3 wins, +3.95, all
signal_exit), 0 open, equity 9,717.38 (cum 148, 82 wins, -282.62;
signal_exit +199.78 / stop_loss -509.72 / take_profit +27.32).
D live-d1 / E live-e2 flat 10,000, 0 trades. F live-f2 18
settlements +0.1424 (down from +0.5784 / +1.0357 / +1.5392 on prior
days; 7 of 18 settlements negative), cum 234 settlements funding
+12.5110 vs fees 10.0002, equity 10,002.51, 0 rebalances, no
liquidation warning. Halt: C manual stop only; reconcile_diff 0.0
all. Audit 24h: candidates 25 (A2/B23) / entries 5 / exits 6 /
rejections 20 (all B low_liquidity; concurrent_cap 0) / no_signal
skips 2,500 / collect_error 16 (Binance -1003 shared-IP ban) /
funding_collect_error 4 / runner cycles 71. Total equity (A/B/D/E/F)
49,678.47 vs 49,674.24 yesterday.

Two hypotheses, fixed BEFORE running (trial ledger 31 -> 33):

H1 (B same-symbol dedup, calendar-aligned re-test): cycle #24 found
the per-series 50/50 split makes cross-interval overlap structurally
impossible in train (15m train 2026-10-03..11-14 vs 1h train
2026-05-04..08-30 do not overlap in calendar time), so its train
criteria could not pass and the promising test result (-6,857.57 ->
-5,247.71) stayed unproven. #24's recorded next question was whether
to re-test with a calendar-aligned split, fixing split and criteria
in advance and discounting that the test period has already been
seen. This cycle does exactly that, with the discount stated: the
second calendar half overlaps #24's test half, so a pass is weaker
evidence than a fresh-data pass would be.
  Method (fixed here): common calendar window = [latest first
  open_time across the 12 series (15m start), now]; each series is
  sliced to that window (fresh per-series balance at the same date;
  ~20-bar indicator warmup at window start) and backtested whole
  (B live defaults, gate v2, fee 0.1%/side + slippage proxy,
  next-bar-open fills). Baseline trades and the dedup-overlay
  accepted trades (cycle #24 apply_filters, dedup=True, applied over
  the whole chronological stream) are then assigned to train/test by
  entry_time against the calendar midpoint of the window. Both
  intervals are present in both halves, so dedup can fire in train.
  Adoption criteria (ALL required, same 5 as #24):
    1. test net PnL improves vs baseline
    2. test expectancy per trade improves
    3. test trades >= 50% of baseline
    4. train expectancy per trade improves
    5. train net PnL improves
  Pass -> implement runner.strategy_same_symbol_dedup for B only and
  restart B under live-v3 / fresh 10,000 (live-v2 record kept
  separate). Fail -> live unchanged. No other dedup variant tried.

H2 (B liquidity-gate counterfactual): today the gate rejected 20 of
23 B candidates (87%), all low_liquidity. Cycle #21 asked this for A
(gate-off failed 3/4, gate protects A); it has not been asked for B.
Variant: min_avg_quote_volume = 0 (liquidity check off; volatility
and slippage-cap checks stay), same calendar window/split and
baseline as H1. As in #21, the slippage proxy is volume-linked but
real book depth is unmeasured, so a pass only licenses a proposal to
the user, NOT a live change today.
  Criteria (ALL required, same strict 4 as #21 H2):
    1. test net PnL improves vs baseline
    2. test expectancy per trade improves
    3. train net PnL improves vs baseline
    4. train expectancy per trade improves

Caveats: common window is short (~85 days from 2026-10-03); both
halves overlap the live period and earlier cycles' data. Comparative
evidence, not proof. B remains negative-expectancy overall in
backtest; dedup / gate changes at best reshape the loss. Paper only;
no order code.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest
from .config import db_path
from .cycle12 import _summarise
from .cycle21 import liquidity_off_cfg
from .cycle24 import apply_filters, evaluate
from .strategies import MeanReversion


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def calendar_window(series_first_open: list[int], now_ms: int):
    """(start, split, end): common window start = latest series start,
    split = calendar midpoint. Pure function for tests."""
    start = max(series_first_open)
    end = now_ms
    return start, (start + end) // 2, end


def split_trades(trades: list[dict], split_ms: int) -> dict:
    return {
        "train": [t for t in trades if t["entry_time"] < split_ms],
        "test": [t for t in trades if t["entry_time"] >= split_ms],
    }


def evaluate_gate_off(baseline: dict, variant: dict) -> dict:
    """Pre-registered strict criteria (#21 H2 level). Pass licenses a
    user proposal only, never a same-day live change."""
    checks = {
        "test_pnl_improves":
            variant["test"]["net_pnl"] > baseline["test"]["net_pnl"],
        "test_expectancy_improves":
            variant["test"]["expectancy"] > baseline["test"]["expectancy"],
        "train_pnl_improves":
            variant["train"]["net_pnl"] > baseline["train"]["net_pnl"],
        "train_expectancy_improves":
            variant["train"]["expectancy"] > baseline["train"]["expectancy"],
    }
    return {"checks": checks, "passes": all(checks.values()),
            "live_change_today": False,
            "note": ("pass only licenses a user proposal; removing a "
                     "safety gate is not a small change")}


def _run_window(conn, cfg, now_ms):
    """Slice every series to the common calendar window and backtest B
    (baseline cfg and liquidity-off cfg) over the whole window."""
    raw = {}
    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            candles = dbmod.load_candles(conn, symbol, interval,
                                         limit=10 ** 9)
            candles = [c for c in candles if c.close_time <= now_ms]
            if len(candles) >= 100:
                raw[(symbol, interval)] = candles
    start, split, end = calendar_window(
        [cs[0].open_time for cs in raw.values()], now_ms)
    b = MeanReversion()
    params = dict(b.default_params)
    out = {}
    for label, run_cfg in (("baseline", cfg),
                           ("liquidity_off", liquidity_off_cfg(cfg))):
        trades, signals, rejections = [], 0, []
        for (symbol, interval), candles in sorted(raw.items()):
            sliced = [c for c in candles if c.open_time >= start]
            res = run_backtest(sliced, b, params, run_cfg,
                               gate_version="v2")
            trades.extend(res["trades"])
            signals += res["signals"]
            rejections.extend(res["rejections"])
        low_liq = sum(1 for r in rejections
                      if any("low_liquidity" in x for x in r["reasons"]))
        out[label] = (trades, {"signals": signals,
                               "rejections": len(rejections),
                               "low_liquidity_rejections": low_liq})
    return start, split, end, out


def run_cycle25(cfg: dict, out_dir: str | Path | None = None) -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    start, split, end, runs = _run_window(conn, cfg, now_ms)

    base_trades, base_meta = runs["baseline"]
    accepted = apply_filters(base_trades, dedup=True)
    accepted_ids = {id(t) for t in accepted}
    blocked = [t for t in base_trades if id(t) not in accepted_ids]
    off_trades, off_meta = runs["liquidity_off"]

    def summarise_split(trades):
        return {half: _summarise(ts)
                for half, ts in split_trades(trades, split).items()}

    baseline = summarise_split(base_trades)
    dedup = summarise_split(accepted)
    blocked_s = summarise_split(blocked)
    gate_off = summarise_split(off_trades)

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("B live defaults; gate v2; common calendar window "
                   f"{_fmt_ms(start)} .. {_fmt_ms(end)}, split at "
                   f"calendar midpoint {_fmt_ms(split)}; trades "
                   "assigned to halves by entry_time; H1 dedup overlay "
                   "(cycle #24 apply_filters) over whole stream; H2 "
                   "min_avg_quote_volume=0 re-run; fee 0.1%/side + "
                   "slippage proxy; next-bar-open fills"),
        "window": {"start": _fmt_ms(start), "split": _fmt_ms(split),
                   "end": _fmt_ms(end)},
        "b_dedup_calendar": {"baseline": baseline, "variant": dedup,
                             "blocked_by_dedup": blocked_s,
                             "verdict": evaluate(baseline, dedup)},
        "b_liquidity_gate_off": {"baseline": baseline,
                                 "variant": gate_off,
                                 "baseline_meta": base_meta,
                                 "variant_meta": off_meta,
                                 "verdict": evaluate_gate_off(baseline,
                                                              gate_off)},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle25.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle25.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def _row(label, c):
    return (f"| {label} | {c['trades']} | {c['win_rate']:.1%} | "
            f"{c['net_pnl']} | {c['expectancy']} | "
            f"{c['max_concurrent']} | {c['worst_24h_realised']} |")


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #25 検証結果（2026-12-27）: "
         "B同銘柄重複禁止（暦期間を揃えた分割）＋B流動性ゲート反実仮想",
         "", f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         "## H1 B same-symbol dedup (calendar-aligned split)", "",
         "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
         "最悪24h |", "|---|---|---|---|---|---|---|"]
    h1 = report["b_dedup_calendar"]
    for half in ("train", "test"):
        L.append(_row(f"baseline {half}", h1["baseline"][half]))
        L.append(_row(f"dedup {half}", h1["variant"][half]))
        L.append(_row(f"  blocked {half}", h1["blocked_by_dedup"][half]))
    L += ["", f"H1判定: {h1['verdict']}", "",
          "## H2 B liquidity gate off", "",
          "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
          "最悪24h |", "|---|---|---|---|---|---|---|"]
    h2 = report["b_liquidity_gate_off"]
    for half in ("train", "test"):
        L.append(_row(f"baseline {half}", h2["baseline"][half]))
        L.append(_row(f"liquidity-off {half}", h2["variant"][half]))
    L += ["",
          f"baseline signals/rejections: {h2['baseline_meta']}",
          f"liquidity-off signals/rejections: {h2['variant_meta']}",
          f"H2判定: {h2['verdict']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle25(load_config(), "results"),
                     ensure_ascii=False, indent=2))
