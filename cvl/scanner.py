"""Scanner: detect candidates from stored candles.

Every candidate MUST carry signal_context — the concrete evidence (numbers)
behind each triggered signal. A candidate without evidence is a bug, not a
feature (this mirrors the reference case's 'Signal Context' idea, adopted as
structure only).
"""
from __future__ import annotations

from .models import Candle, SignalCandidate


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def evaluate_symbol(candles: list[Candle], cfg_scan: dict) -> SignalCandidate | None:
    """Evaluate the latest candle of one series. Pure function (testable)."""
    min_candles = int(cfg_scan.get("min_candles", 30))
    if len(candles) < min_candles:
        return None
    last = candles[-1]
    signals: list[str] = []
    ctx: dict = {"close": last.close, "candle_open_time": last.open_time}

    # 1) Breakout: close above the highest high of the previous `lookback` candles
    lb = int(cfg_scan.get("breakout_lookback", 24))
    prev = candles[-1 - lb:-1] if len(candles) > lb else candles[:-1]
    if prev:
        prev_high = max(c.high for c in prev)
        ctx["breakout"] = {"prev_high": prev_high, "lookback": len(prev),
                           "close_vs_prev_high_pct": (last.close / prev_high - 1) if prev_high else 0.0}
        if last.close > prev_high:
            signals.append("breakout_prev_high")

    # 2) Volume surge: latest volume vs mean of previous `lookback` candles
    vlb = int(cfg_scan.get("volume_lookback", 24))
    prev_vols = [c.volume for c in (candles[-1 - vlb:-1] if len(candles) > vlb else candles[:-1])]
    if prev_vols:
        avg_vol = _mean(prev_vols)
        ratio = (last.volume / avg_vol) if avg_vol else 0.0
        ctx["volume"] = {"last": last.volume, "avg_prev": avg_vol, "ratio": ratio}
        if ratio >= float(cfg_scan.get("volume_surge_ratio", 1.5)):
            signals.append("volume_surge")

    # 3) Momentum: return over `lookback` candles
    mlb = int(cfg_scan.get("momentum_lookback", 6))
    if len(candles) > mlb:
        base = candles[-1 - mlb].close
        ret = (last.close / base - 1) if base else 0.0
        ctx["momentum"] = {"lookback": mlb, "return_pct": ret}
        if ret >= float(cfg_scan.get("momentum_threshold_pct", 0.02)):
            signals.append("momentum")

    if not signals:
        return None
    score = float(len(signals))
    if "volume" in ctx:
        score += min(ctx["volume"]["ratio"], 5.0) / 5.0
    if "momentum" in ctx:
        score += min(abs(ctx["momentum"]["return_pct"]), 0.2) * 5
    return SignalCandidate(symbol=last.symbol, interval=last.interval,
                           detected_at=last.close_time, price=last.close,
                           signals=signals, signal_context=ctx, score=round(score, 4))


def scan_all(conn, cfg: dict) -> list[SignalCandidate]:
    """Scan configured symbols at the scanner interval; audit every outcome."""
    from . import db as dbmod
    interval = cfg["scanner"].get("interval", "1h")
    found: list[SignalCandidate] = []
    for symbol in cfg["symbols"]:
        candles = dbmod.load_candles(conn, symbol, interval, limit=500)
        cand = evaluate_symbol(candles, cfg["scanner"]) if candles else None
        if cand is None:
            dbmod.audit(conn, "skipped", symbol, interval,
                        "no_signal_or_insufficient_data",
                        {"candles_available": len(candles)})
        else:
            dbmod.audit(conn, "candidate", symbol, interval,
                        ",".join(cand.signals), cand.to_dict())
            found.append(cand)
    return sorted(found, key=lambda c: c.score, reverse=True)
