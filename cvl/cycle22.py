"""Research cycle #22 (2026-12-24): missed 15m bars + F jackknife.

Live observation (DB, 2026-12-24 13:01 UTC, trailing 24h, cycle 1358,
cvl-runner active): A live-v4 (first day) 7 entries / 6 exits
(2 wins, -26.86, all volume_drop_exit), 1 open (BTC 1h), equity
9,980.43; the cycle #21 concurrent cap never fired (0 concurrent_cap
rejections). B live-v2 4 entries / 4 exits (2 wins, -5.78, all
signal_exit), equity 9,727.45 (cum 134, 76 wins, -272.55;
signal_exit +209.85 / stop_loss -509.72 / take_profit +27.32).
D live-d1 / E live-e2 flat 10,000, 0 trades. F live-f2 18 settlements
+1.5392, cum 180 settlements funding +10.7545 -- first time above
cum fees 10.0002 -- equity 10,000.75, 0 rebalances, no liquidation
warning. Halt: C manual stop only; reconcile_diff 0.0 all.
Audit 24h: candidates 18 (A9/B9) / entries 11 / exits 10 / gate
rejections 7 (A2/B5, all low_liquidity) / no_signal skips 2,202 /
collect_error 4 (Binance -1003 shared-IP ban) / runner cycles 63.

Cadence observation: only 60 of the 96 distinct 15m candle open
times in 24h were ever evaluated as the latest bar by A/B (1h: all
24). A run-once cycle itself takes ~35s (runner.log); the gap is
the 900s sleep plus host pauses (median cycle gap 25.9 min, max
40.2 min). So live A/B effectively subsample 15m decision bars.

Two hypotheses, fixed BEFORE running (trial ledger 25 -> 27):

H1 (cadence subsampling cost): full evaluation of every 15m bar has
higher expectancy per trade than stride-2 decision subsampling
(15m only; 1h always full, matching live coverage). Stride 2 is the
deterministic proxy for the observed ~62% coverage; both phases
(0 and 1) are run and averaged -- phase is never selected on.
A uses live-v4 params (volume_persistence=1) with the cap=3 overlay
on both variants; B uses live default params, no cap (cycle #12
rejected it). Criteria for "missed bars are a material cost"
(ALL required): full expectancy > stride-2 phase-averaged
expectancy in train AND test, for A AND for B (4 checks).
Pass -> only licenses a proposal to the user (catch-up evaluation
changes fill semantics; host pauses cannot be fixed in the loop).
Fail -> no cadence change; missed bars are not a demonstrated cost
(and fewer negative-expectancy trades mechanically lose less --
net PnL is reported descriptively, expectancy decides).

H2 (F single-symbol dependence): F cum funding just crossed cum
fees live; is the carry edge carried by one symbol? Drop-one
jackknife over the cycle #10 always-on model: remove each symbol
in turn (per-symbol notional unchanged, dropped share sits idle),
same chronological 50/50 split as cycle #10. Criteria for
"robust" (ALL required): every drop-one train net > 0, every
drop-one test net > 0, and worst drop-one test net >= 50% of the
full-6 test net. Either outcome changes nothing live today
(allocation/weights are the user's decision); a fail flags
concentration to the user with numbers.

Caveats: intraday history is short and the test half overlaps the
live period (comparative evidence, not proof). Stride model keeps
intrabar stop/take-profit on every bar, while live checks stops
per cycle, so it understates exit delay. F model ignores basis /
liquidation / margin top-ups (cycles #14/#16/#17). Paper only.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbmod
from .backtest import run_backtest
from .config import db_path
from .cycle10 import SYMBOLS, fetch_funding, run_carry
from .cycle12 import _load_series, _summarise, apply_cap
from .strategies import MeanReversion, MomentumBreakout

STRIDE = 2
A_CAP = 3


def _fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _run_half(series, cfg, strategy, params, half, stride=1, phase=0):
    trades = []
    for (symbol, interval), (train, test, _idx) in sorted(series.items()):
        candles = test if half == "test" else train
        s = stride if interval == "15m" else 1
        res = run_backtest(candles, strategy, params, cfg,
                           gate_version="v2", decision_stride=s,
                           decision_phase=phase if s > 1 else 0)
        trades.extend(res["trades"])
    return trades


def phase_average(summaries: list[dict]) -> dict:
    """Mean of per-phase summaries (phase is averaged, never chosen)."""
    keys = ("trades", "wins", "win_rate", "net_pnl", "expectancy",
            "max_concurrent", "worst_24h_realised")
    return {k: round(sum(s[k] for s in summaries) / len(summaries), 2)
            for k in keys}


def evaluate_cadence(full: dict, stride_avg: dict) -> dict:
    """full/stride_avg: {strategy_label: {half: summary}}."""
    checks = {}
    for label in full:
        for half in ("train", "test"):
            checks[f"{label}_{half}_full_expectancy_higher"] = (
                full[label][half]["expectancy"]
                > stride_avg[label][half]["expectancy"])
    return {"checks": checks,
            "missed_bars_material_cost": all(checks.values()),
            "live_change_today": False,
            "note": ("pass only licenses a user proposal; catch-up "
                     "evaluation changes fill semantics")}


def evaluate_jackknife(full: dict, drop_one: dict) -> dict:
    """full/drop_one: {half: run_carry result} / {symbol: {half: ...}}."""
    worst_test = min(v["test"]["net_pnl"] for v in drop_one.values())
    checks = {
        "all_drop_one_train_positive": all(
            v["train"]["net_pnl"] > 0 for v in drop_one.values()),
        "all_drop_one_test_positive": all(
            v["test"]["net_pnl"] > 0 for v in drop_one.values()),
        "worst_drop_one_test_at_least_half_of_full": (
            worst_test >= 0.5 * full["test"]["net_pnl"]),
    }
    return {"checks": checks, "robust": all(checks.values()),
            "worst_drop_one_test_net": worst_test,
            "live_change_today": False}


def run_cycle22(cfg: dict, out_dir: str | Path | None = None,
                cache_dir: str | Path = "data/funding_cache") -> dict:
    conn = dbmod.connect(db_path(cfg))
    now_ms = int(time.time() * 1000)
    series = _load_series(conn, cfg, now_ms)

    a = MomentumBreakout()
    b = MeanReversion()
    specs = {
        "A": (a, dict(a.default_params, volume_persistence=1), A_CAP),
        "B": (b, dict(b.default_params), None),
    }
    full, stride_phases, stride_avg = {}, {}, {}
    for label, (strat, params, cap) in specs.items():
        full[label], stride_phases[label], stride_avg[label] = {}, {}, {}
        for half in ("train", "test"):
            trades = _run_half(series, cfg, strat, params, half)
            if cap:
                trades = apply_cap(trades, cap)
            full[label][half] = _summarise(trades)
            per_phase = []
            for phase in range(STRIDE):
                t = _run_half(series, cfg, strat, params, half,
                              stride=STRIDE, phase=phase)
                if cap:
                    t = apply_cap(t, cap)
                per_phase.append(_summarise(t))
            stride_phases[label][half] = per_phase
            stride_avg[label][half] = phase_average(per_phase)

    funding = {s: fetch_funding(s, Path(cache_dir)) for s in SYMBOLS}
    all_times = sorted(t for v in funding.values() for t, _ in v)
    t0, t1 = all_times[0], all_times[-1] + 1
    split = (t0 + t1) // 2

    def carry(f):
        return {"train": run_carry(f, False, t_start=t0, t_end=split),
                "test": run_carry(f, False, t_start=split, t_end=t1)}

    f_full = carry(funding)
    drop_one = {s: carry({k: v for k, v in funding.items() if k != s})
                for s in SYMBOLS}

    report = {
        "generated_at": _fmt_ms(now_ms),
        "method": ("H1: A live-v4 params + cap3 overlay, B live "
                   "defaults; gate v2; 50/50 split per series; "
                   "stride-2 decision bars on 15m only, phases 0/1 "
                   "averaged, 1h full; H2: cycle #10 always-on "
                   "carry drop-one jackknife, per-symbol notional "
                   "unchanged, cycle #10 split"),
        "cadence": {"full": full, "stride2_phases": stride_phases,
                    "stride2_phase_avg": stride_avg,
                    "verdict": evaluate_cadence(full, stride_avg)},
        "f_jackknife": {"full": f_full, "drop_one": drop_one,
                        "split_ms": split,
                        "verdict": evaluate_jackknife(f_full, drop_one)},
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle22.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (out / "cycle22.md").write_text(render_markdown(report),
                                        encoding="utf-8")
    return report


def render_markdown(report: dict) -> str:
    L = ["# 研究サイクル #22 検証結果（2026-12-24）: "
         "15分足の評価漏れとFジャックナイフ", "",
         f"生成: {report['generated_at']}",
         f"方法: {report['method']}", "",
         "## H1 ケイデンス（stride2、位相平均）", "",
         "| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | "
         "最悪24h |", "|---|---|---|---|---|---|---|"]
    cad = report["cadence"]
    for label in ("A", "B"):
        for half in ("train", "test"):
            for name, src in (("full", cad["full"]),
                              ("stride2avg", cad["stride2_phase_avg"])):
                c = src[label][half]
                L.append(f"| {label} {name} {half} | {c['trades']} | "
                         f"{c['win_rate']:.1%} | {c['net_pnl']} | "
                         f"{c['expectancy']} | {c['max_concurrent']} | "
                         f"{c['worst_24h_realised']} |")
    L += ["", f"H1判定: {cad['verdict']}", "",
          "## H2 F drop-one ジャックナイフ", "",
          "| 除外 | train純利益 | test純利益 | test最大DD% |",
          "|---|---|---|---|"]
    fj = report["f_jackknife"]
    L.append(f"| なし（6銘柄） | {fj['full']['train']['net_pnl']} | "
             f"{fj['full']['test']['net_pnl']} | "
             f"{fj['full']['test']['max_dd_pct']} |")
    for sym, v in fj["drop_one"].items():
        L.append(f"| {sym} | {v['train']['net_pnl']} | "
                 f"{v['test']['net_pnl']} | {v['test']['max_dd_pct']} |")
    L += ["", f"H2判定: {fj['verdict']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    from .config import load_config
    print(json.dumps(run_cycle22(load_config(), "results"),
                     ensure_ascii=False, indent=2))
