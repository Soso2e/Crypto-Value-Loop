"""Core dataclasses. No I/O here."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass(frozen=True)
class Candle:
    symbol: str
    interval: str
    open_time: int  # ms epoch (UTC)
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_time: int
    quote_volume: float
    trades: int

    @property
    def range_pct(self) -> float:
        if self.open == 0:
            return 0.0
        return (self.high - self.low) / self.open


@dataclass
class SignalCandidate:
    symbol: str
    interval: str
    detected_at: int  # ms epoch of the triggering candle close_time
    price: float
    signals: list[str]  # e.g. ["breakout_1h", "volume_surge"]
    signal_context: dict[str, Any]  # mandatory human-readable evidence
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RiskDecision:
    symbol: str
    approved: bool
    reasons: list[str] = field(default_factory=list)  # rejection reasons / notes
    position_notional_usdt: float = 0.0
    position_qty: float = 0.0
    estimated_slippage_pct: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
