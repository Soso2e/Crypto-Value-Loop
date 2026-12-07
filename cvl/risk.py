"""Risk gate: programmatic verification between AI/signal and execution.

This layer — not the scanner, not any AI — has the final say. It implements
the CEX analogue of the reference case's 'Rug Check' (liquidity / volatility /
data-sanity exclusion), balance-linked position sizing (never a fixed amount),
and a configurable slippage cap.

Slippage cap default 1.9% comes from the unverified anecdote and is treated
strictly as a hypothesis (see docs/research.md), externalised in config.json.
"""
from __future__ import annotations

from .models import Candle, RiskDecision, SignalCandidate


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


# --- STEP 3 v2: timeframe-normalised liquidity threshold -------------------
# v1 compared the per-candle average quote volume directly against
# min_avg_quote_volume, a value calibrated for 1h candles. A 15m candle
# structurally carries ~1/4 of an hour's volume, so v1 systematically
# rejected liquid 15m series (STEP 2 finding: 513 test rejections, all
# low_liquidity, concentrated in DOGE/BNB/XRP 15m). v2 converts the average
# per-candle volume to a per-hour rate before comparing, so the threshold
# means the same thing on every timeframe. v1 stays the default so STEP 2
# results remain reproducible; callers opt into v2 explicitly and results
# are labelled with the gate version — never mixed with v1.
INTERVAL_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30,
                    "1h": 60, "2h": 120, "4h": 240, "1d": 1440}


def hourly_volume(avg_quote_volume_per_candle: float, interval: str) -> float:
    """Per-candle average quote volume -> per-hour quote volume rate."""
    minutes = INTERVAL_MINUTES.get(interval)
    if not minutes:
        return avg_quote_volume_per_candle
    return avg_quote_volume_per_candle * (60.0 / minutes)


def estimate_slippage_pct(candles: list[Candle], notional_usdt: float) -> float:
    """Crude slippage proxy: notional relative to recent quote volume.

    Real slippage needs order-book depth (STEP 2: use /api/v3/depth).
    Proxy: if one order is X% of the average hourly quote volume, assume
    slippage grows roughly linearly at 0.1 * X (capped). Documented as a proxy.
    """
    if not candles:
        return 1.0
    avg_qv = _mean([c.quote_volume for c in candles[-24:]])
    if avg_qv <= 0:
        return 1.0
    share = notional_usdt / avg_qv
    return min(0.5, share * 0.1)


def calculate_position_size(balance_usdt: float, price: float,
                            volatility_pct: float, cfg_risk: dict) -> tuple[float, float]:
    """Balance-linked sizing. Returns (notional_usdt, qty).

    notional = balance * risk_fraction, scaled down when volatility is high,
    and hard-capped at balance * max_position_fraction. Scales with balance:
    double the balance -> double the size (never a fixed amount).
    """
    if balance_usdt <= 0 or price <= 0:
        return 0.0, 0.0
    risk_fraction = float(cfg_risk.get("risk_fraction_per_trade", 0.02))
    # Volatility adjustment: at 5% candle range, trade at half the base risk.
    vol_adj = 1.0 / (1.0 + max(volatility_pct, 0.0) / 0.05)
    notional = balance_usdt * risk_fraction * 10 * vol_adj  # risk budget -> notional scale
    cap = balance_usdt * float(cfg_risk.get("max_position_fraction", 0.25))
    notional = min(notional, cap, balance_usdt)
    return round(notional, 2), (notional / price if price else 0.0)


def evaluate(cand: SignalCandidate, candles: list[Candle],
             balance_usdt: float, cfg_risk: dict,
             gate_version: str = "v1") -> RiskDecision:
    reasons: list[str] = []
    lb = int(cfg_risk.get("volatility_lookback", 24))
    recent = candles[-lb:] if candles else []

    # --- Exclusion checks (CEX Rug Check analogue) ---
    avg_qv = _mean([c.quote_volume for c in recent]) if recent else 0.0
    min_qv = float(cfg_risk.get("min_avg_quote_volume", 1_000_000))
    if gate_version == "v2":
        # Compare the per-hour volume rate against the (hourly) threshold.
        if hourly_volume(avg_qv, cand.interval) < min_qv:
            reasons.append(
                f"low_liquidity: hourly_quote_volume="
                f"{hourly_volume(avg_qv, cand.interval):.0f} < min={min_qv:.0f} (gate v2)")
    elif avg_qv < min_qv:
        reasons.append(f"low_liquidity: avg_quote_volume={avg_qv:.0f} < min={min_qv:.0f}")
    avg_range = _mean([c.range_pct for c in recent]) if recent else 1.0
    max_vol = float(cfg_risk.get("max_volatility_pct", 0.12))
    if avg_range > max_vol:
        reasons.append(f"excess_volatility: avg_range_pct={avg_range:.4f} > max={max_vol}")
    if not recent:
        reasons.append("no_market_data")

    # --- Sizing (only meaningful if data exists) ---
    notional, qty = (0.0, 0.0)
    slip = 1.0
    if recent and not reasons:
        notional, qty = calculate_position_size(balance_usdt, cand.price, avg_range, cfg_risk)
        slip = estimate_slippage_pct(recent, notional)
        max_slip = float(cfg_risk.get("max_slippage_pct", 0.019))
        if slip > max_slip:
            reasons.append(f"slippage_too_high: est={slip:.4f} > cap={max_slip} (hypothesis value)")

    approved = not reasons
    return RiskDecision(symbol=cand.symbol, approved=approved, reasons=reasons,
                        position_notional_usdt=notional if approved else 0.0,
                        position_qty=qty if approved else 0.0,
                        estimated_slippage_pct=slip)
