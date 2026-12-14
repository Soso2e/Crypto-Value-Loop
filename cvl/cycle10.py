"""Research cycle #10 (2026-12-15): funding-rate carry data routes +
delta-neutral carry backtest.

User instruction (2026-12-15 00:09 JST): "もっと革命起こして" ->
investigate the funding-carry data route for real. Cycle #6-era
rejection (2026-12-13) rested on: Binance futures API geo-blocked
from this VM, archive monthly/delayed only, and no two-leg +
margin + funding-settlement accounting in the runner. This cycle
re-measures the routes and, because a deep history route exists,
runs the carry backtest that was previously impossible.

ROUTE MEASUREMENTS (2026-12-15, this VM, via egress proxy; details
in results/cycle10.md):
  - Binance fapi.binance.com fundingRate: HTTP 451 (geo-blocked).
  - Bybit api.bybit.com funding history: HTTP 403 (CloudFront geo).
  - OKX www.okx.com funding-rate + funding-rate-history: HTTP 200,
    all 6 symbols, current/next rate live, history ~291 rows
    (~97 days, 8h) per symbol. LIVE route exists.
  - Hyperliquid api.hyperliquid.xyz fundingHistory: HTTP 200,
    hourly funding, history back to 2023-05, 500 rows/page.
    LIVE route exists (BTC/ETH/SOL/DOGE/XRP listed; BNB not).
  - Binance data.binance.vision archive fundingRate monthly zips:
    HTTP 200 back to 2020-01, latest complete month 2026-11,
    current month 404. Deep history, ~2-week delay. BACKTEST route.

HYPOTHESES (TWO trials, fixed before running; trial ledger 13 -> 15):
  H1 always-on delta-neutral carry: spot long + perp short, equal
     notional across the 6 symbols, held continuously, collect
     funding every settlement (8h).
  H2 conditional carry (He et al. style): hold a symbol only while
     its trailing 21 settlements (7 days) average funding > 0,
     evaluated at each settlement using only past settlements;
     switching pays full round-trip fees.
No other threshold, window, or weighting is tried.

MODEL (simple, stated plainly): capital 10,000 USDT. Notional per
symbol = capital / 1.5 / 6 (spot leg fully funded + perp margin at
50% of notional, i.e. 2x on the perp leg; total capital = 1.5x
notional). PnL = sum(funding_rate * notional) while held, minus
fees: spot 0.1%/side + perp 0.05%/side = 0.3% of notional per
round trip (entry+exit). Basis (perp-spot price gap) change,
liquidation, margin calls, and spot/perp price PnL are NOT
modelled: delta-neutral price PnL cancels only if both legs are
held to the same notional and neither leg is liquidated. With 50%
margin, a perp short is liquidated after roughly a +50% adverse
move before margin top-up; that tail is real and unmodelled here.
Equity curve is marked at each settlement (funding - fees).

DATA: Binance archive monthly fundingRate zips, 2020-01..2026-11,
6 symbols (symbols enter when their archive starts; a symbol with
no data yet contributes 0 and its capital share sits idle -- this
understates early-period yield, noted not fixed). Chronological
50/50 train/test split on the common timeline, same convention as
cycles #4-#9. The test half overlaps data seen by prior cycles in
calendar terms but funding rates themselves were never used before.

PRE-REGISTERED CRITERIA (fixed before running; a variant is a
"pass" only if ALL hold):
  1. test net PnL > 0 after fees
  2. test max DD <= 16.6% (E live-e2 taper test DD, cycle #9)
  3. test net PnL > 0 with fees doubled (sensitivity)
  4. train net PnL > 0 after fees
PASSING DOES NOT DEPLOY LIVE: the runner has no two-leg/margin/
funding accounting, so even a pass means "build the accounting,
then paper-trade", per the task constraint. A fail means carry
stays rejected on evidence, not on route availability.
"""
from __future__ import annotations

import csv
import io
import json
import subprocess
import zipfile
from pathlib import Path

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]
CAPITAL = 10_000.0
CAPITAL_PER_NOTIONAL = 1.5
ROUND_TRIP_FEE = 0.003  # spot 0.1%x2 + perp 0.05%x2, fraction of notional
COND_WINDOW = 21        # trailing settlements (7 days at 8h)
ARCHIVE = "https://data.binance.vision/data/futures/um/monthly/fundingRate"


def fetch_funding(symbol: str, cache_dir: Path,
                  start: str = "2020-01", end: str = "2026-11") -> list[tuple[int, float]]:
    """Download monthly archive zips (cached), return sorted
    [(calc_time_ms, funding_rate)]. Missing months are skipped."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    rows: dict[int, float] = {}
    y, m = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    while (y, m) <= (ey, em):
        ym = f"{y:04d}-{m:02d}"
        zpath = cache_dir / f"{symbol}-fundingRate-{ym}.zip"
        if not zpath.exists():
            url = f"{ARCHIVE}/{symbol}/{symbol}-fundingRate-{ym}.zip"
            r = subprocess.run(
                ["curl", "-s", "-o", str(zpath), "-w", "%{http_code}",
                 "--max-time", "30", url],
                capture_output=True, text=True)
            if r.stdout.strip() != "200":
                zpath.unlink(missing_ok=True)
        if zpath.exists():
            with zipfile.ZipFile(zpath) as z:
                name = z.namelist()[0]
                text = z.read(name).decode()
            for row in csv.DictReader(io.StringIO(text)):
                rows[int(row["calc_time"])] = float(row["last_funding_rate"])
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return sorted(rows.items())


def run_carry(funding: dict[str, list[tuple[int, float]]],
              conditional: bool, fee_mult: float = 1.0,
              t_start: int | None = None, t_end: int | None = None) -> dict:
    """Delta-neutral carry over [t_start, t_end). Equity marked at
    each settlement across all symbols (merged timeline)."""
    notional = CAPITAL / CAPITAL_PER_NOTIONAL / len(SYMBOLS)
    fee_rt = ROUND_TRIP_FEE * fee_mult * notional
    events = []  # (time, symbol, rate, trailing_avg_or_None)
    for sym, series in funding.items():
        rates = [r for _, r in series]
        for i, (t, r) in enumerate(series):
            if t_start is not None and not (t_start <= t < t_end):
                continue
            trail = (sum(rates[i - COND_WINDOW:i]) / COND_WINDOW
                     if i >= COND_WINDOW else None)
            events.append((t, sym, r, trail))
    events.sort()
    held: dict[str, bool] = {s: False for s in funding}
    equity = CAPITAL
    peak = CAPITAL
    max_dd = 0.0
    funding_sum = 0.0
    fees_sum = 0.0
    switches = 0
    neg_settlements = 0
    held_settlements = 0
    curve = []
    for t, sym, rate, trail in events:
        want = (trail is not None and trail > 0) if conditional else True
        if want and not held[sym]:
            equity -= fee_rt / 2
            fees_sum += fee_rt / 2
            held[sym] = True
            switches += 1
        elif not want and held[sym]:
            equity -= fee_rt / 2
            fees_sum += fee_rt / 2
            held[sym] = False
            switches += 1
        if held[sym]:
            pnl = rate * notional
            equity += pnl
            funding_sum += pnl
            held_settlements += 1
            if rate < 0:
                neg_settlements += 1
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)
        curve.append((t, equity))
    # close any open legs at the end, paying exit fees
    for sym, h in held.items():
        if h:
            equity -= fee_rt / 2
            fees_sum += fee_rt / 2
    peak = max(peak, equity)
    if peak > 0:
        max_dd = max(max_dd, (peak - equity) / peak)
    years = ((events[-1][0] - events[0][0]) / (365.25 * 86400 * 1000)
             if len(events) > 1 else 0.0)
    net = equity - CAPITAL
    return {
        "net_pnl": round(net, 2),
        "final_equity": round(equity, 2),
        "max_dd_pct": round(max_dd * 100, 3),
        "funding_collected": round(funding_sum, 2),
        "fees_paid": round(fees_sum, 2),
        "switches": switches,
        "held_settlements": held_settlements,
        "negative_settlements": neg_settlements,
        "years": round(years, 2),
        "ann_return_on_capital_pct": round(
            ((equity / CAPITAL) ** (1 / years) - 1) * 100, 2) if years > 0 and equity > 0 else None,
        "curve_points": len(curve),
    }


def run_cycle10(cache_dir: str | Path = "data/funding_cache",
                out_dir: str | Path | None = None) -> dict:
    cache = Path(cache_dir)
    funding = {s: fetch_funding(s, cache) for s in SYMBOLS}
    coverage = {s: {"rows": len(v),
                    "first": v[0][0] if v else None,
                    "last": v[-1][0] if v else None}
                for s, v in funding.items()}
    all_times = sorted(t for v in funding.values() for t, _ in v)
    t0, t1 = all_times[0], all_times[-1] + 1
    split = (t0 + t1) // 2
    report: dict = {"coverage": coverage, "split_ms": split,
                    "period": [t0, t1], "variants": {}}
    for name, cond in [("always_on", False), ("conditional_7d", True)]:
        v = {
            "train": run_carry(funding, cond, t_start=t0, t_end=split),
            "test": run_carry(funding, cond, t_start=split, t_end=t1),
            "test_fees_x2": run_carry(funding, cond, fee_mult=2.0,
                                      t_start=split, t_end=t1),
            "full": run_carry(funding, cond, t_start=t0, t_end=t1),
        }
        v["criteria"] = {
            "1_test_net_positive": v["test"]["net_pnl"] > 0,
            "2_test_dd_le_16_6": v["test"]["max_dd_pct"] <= 16.6,
            "3_test_fees_x2_positive": v["test_fees_x2"]["net_pnl"] > 0,
            "4_train_net_positive": v["train"]["net_pnl"] > 0,
        }
        v["pass"] = all(v["criteria"].values())
        report["variants"][name] = v
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cycle10.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False))
        (out / "cycle10.md").write_text(render_markdown(report))
    return report


def _fmt_ms(ms: int | None) -> str:
    if ms is None:
        return "-"
    import datetime
    return datetime.datetime.fromtimestamp(
        ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def render_markdown(report: dict) -> str:
    lines = ["# Cycle #10: funding carry routes + backtest (2026-12-15)", ""]
    lines.append("## Archive coverage (Binance data.binance.vision)")
    lines.append("")
    lines.append("| symbol | settlements | first | last |")
    lines.append("|---|---|---|---|")
    for s, c in report["coverage"].items():
        lines.append(f"| {s} | {c['rows']} | {_fmt_ms(c['first'])} | {_fmt_ms(c['last'])} |")
    lines.append("")
    lines.append(f"Split (50/50): {_fmt_ms(report['split_ms'])}")
    lines.append("")
    for name, v in report["variants"].items():
        lines.append(f"## {name} -- {'PASS' if v['pass'] else 'FAIL'}")
        lines.append("")
        lines.append("| segment | net PnL | max DD % | funding | fees | switches | neg/held | ann. return % |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for seg in ["train", "test", "test_fees_x2", "full"]:
            r = v[seg]
            lines.append(
                f"| {seg} | {r['net_pnl']} | {r['max_dd_pct']} | "
                f"{r['funding_collected']} | {r['fees_paid']} | {r['switches']} | "
                f"{r['negative_settlements']}/{r['held_settlements']} | "
                f"{r['ann_return_on_capital_pct']} |")
        lines.append("")
        lines.append("Criteria: " + ", ".join(
            f"{k}={'OK' if val else 'NG'}" for k, val in v["criteria"].items()))
        lines.append("")
    lines.append("Model limits: basis change, liquidation and margin "
                 "calls unmodelled; see cvl/cycle10.py docstring.")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = run_cycle10(out_dir="results")
    print(json.dumps(rep, indent=2, ensure_ascii=False))
