"""Trading strategies for STEP 2 backtesting.

Each strategy is a pure function of the candle prefix ending at bar i:
``entry_signal(candles, i, params) -> bool`` may only read candles[0..i].
That is the structural guarantee against look-ahead bias — the backtest
engine calls it with the full series but the function never indexes beyond
``i``, and tests verify that mutating future candles cannot change past
signals.

Strategies never execute anything. They only answer "would enter here?"
plus strategy-specific exit preferences. Risk gating, sizing, costs and
fills all live in cvl/backtest.py + cvl/risk.py (AI/signal vs execution
separation, same as STEP 1).
"""
from __future__ import annotations

import math

from .models import Candle


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _stdev(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def sma(values: list[float], window: int, end: int) -> float | None:
    """Simple moving average of values[end-window+1 .. end] inclusive."""
    if end - window + 1 < 0:
        return None
    return _mean(values[end - window + 1:end + 1])


def rsi(closes: list[float], period: int, end: int) -> float | None:
    """Wilder-style RSI computed from scratch over closes[.. end].

    Uses the simple (non-smoothed) average of gains/losses over the last
    `period` changes ending at `end` — deterministic and prefix-only.
    """
    if end - period < 0:
        return None
    gains, losses = 0.0, 0.0
    for j in range(end - period + 1, end + 1):
        d = closes[j] - closes[j - 1]
        if d > 0:
            gains += d
        else:
            losses -= d
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100.0 - 100.0 / (1.0 + rs)


# ---------------------------------------------------------------------------
# Strategy A: momentum / breakout (STEP 1 scanner conditions, strategised)
# ---------------------------------------------------------------------------

class MomentumBreakout:
    """Close breaks the highest high of the previous `breakout_lookback`
    candles AND volume surges to >= `volume_surge_ratio` x its trailing mean.

    This is the STEP 1 scanner's breakout+volume conditions turned into a
    strategy. The reference anecdote's "past-1-hour high breakout" is the
    same family; the lookback is a parameter to tune on train data only.
    """
    name = "A_momentum_breakout"
    intervals = ("15m", "1h")
    default_params = {"breakout_lookback": 24, "volume_surge_ratio": 1.5}
    grid = [{"breakout_lookback": lb, "volume_surge_ratio": vs}
            for lb in (12, 24, 48) for vs in (1.3, 1.5, 2.0)]
    # Exit hypothesis set: includes the anecdote's volume-collapse exit.
    exit_cfg = {"take_profit_pct": 0.06, "stop_loss_pct": 0.03,
                "volume_drop_exit": True, "volume_drop_ratio": 0.4}

    def entry_signal(self, candles: list[Candle], i: int, params: dict) -> bool:
        lb = int(params["breakout_lookback"])
        if i < lb:
            return False
        prev = candles[i - lb:i]
        prev_high = max(c.high for c in prev)
        if candles[i].close <= prev_high:
            return False
        avg_vol = _mean([c.volume for c in prev])
        if avg_vol <= 0:
            return False
        if candles[i].volume / avg_vol < float(params["volume_surge_ratio"]):
            return False
        # Optional volume-persistence filter (research cycle #2, default
        # off so STEP 2 / live-v2 behaviour is unchanged): also require
        # the PREVIOUS bar's volume to be at least the trailing mean, so
        # a one-bar spike with no follow-through interest is skipped.
        if params.get("volume_persistence"):
            if candles[i - 1].volume < avg_vol:
                return False
        # Optional breakout-extension cap (research cycle #27, default
        # off): skip breakouts whose signal close is already more than
        # this fraction above the previous high (chasing an extended
        # move that then fades into a volume_drop_exit).
        ext = float(params.get("max_breakout_extension_pct", 0) or 0)
        if ext > 0 and candles[i].close > prev_high * (1.0 + ext):
            return False
        # Optional close-location filter (research cycle #28, default
        # off): require the signal bar to close in the upper part of
        # its own range, (close-low)/(high-low) >= min_close_location,
        # so breakouts that already faded intrabar are skipped.
        mcl = params.get("min_close_location")
        if mcl is not None:
            rng = candles[i].high - candles[i].low
            if rng <= 0 or (candles[i].close - candles[i].low) / rng < float(mcl):
                return False
        return True

    def signal_exit(self, candles: list[Candle], i: int, params: dict,
                    entry_index: int) -> bool:
        return False


# ---------------------------------------------------------------------------
# Strategy B: mean reversion (RSI + Bollinger-style z-score, self-computed)
# ---------------------------------------------------------------------------

class MeanReversion:
    """Buy an oversold dip: z-score of close vs SMA(window) <= -z_entry
    AND RSI(rsi_period) <= rsi_oversold. Exit early when price reverts to
    the mean (close >= SMA) — that is this strategy's own exit signal.
    """
    name = "B_mean_reversion"
    intervals = ("15m", "1h")
    default_params = {"window": 20, "z_entry": 2.0,
                      "rsi_period": 14, "rsi_oversold": 35.0}
    grid = [{"window": w, "z_entry": z, "rsi_period": 14, "rsi_oversold": 35.0}
            for w in (14, 20, 30) for z in (1.5, 2.0, 2.5)]
    exit_cfg = {"take_profit_pct": 0.04, "stop_loss_pct": 0.03,
                "volume_drop_exit": False, "volume_drop_ratio": 0.4}

    def _zscore(self, candles: list[Candle], i: int, window: int) -> float | None:
        if i - window + 1 < 0:
            return None
        closes = [c.close for c in candles[i - window + 1:i + 1]]
        m, sd = _mean(closes), _stdev(closes)
        if sd <= 0:
            return None
        return (candles[i].close - m) / sd

    def entry_signal(self, candles: list[Candle], i: int, params: dict) -> bool:
        window = int(params["window"])
        z = self._zscore(candles, i, window)
        if z is None or z > -float(params["z_entry"]):
            return False
        closes = [c.close for c in candles[:i + 1]]
        r = rsi(closes, int(params["rsi_period"]), i)
        if r is None or r > float(params["rsi_oversold"]):
            return False
        # Optional volume-shock condition (research cycle #3, default off
        # so STEP 2 / live-v2 behaviour is unchanged): only buy the dip
        # when the signal bar's volume is at least `volume_shock_ratio` x
        # the mean of the previous `window` bars (capitulation / liquidity
        # provision concentration hypothesis, docs/prior_research.md #4).
        shock = float(params.get("volume_shock_ratio", 0) or 0)
        if shock > 0:
            if i < window:
                return False
            prev_mean = _mean([c.volume for c in candles[i - window:i]])
            if prev_mean <= 0 or candles[i].volume < shock * prev_mean:
                return False
        # Optional uptick confirmation (research cycle #27, default
        # off): only buy the dip once the signal bar closes above the
        # previous bar's close (first sign the fall has paused, rather
        # than catching a still-falling knife).
        if params.get("require_uptick"):
            if i < 1 or candles[i].close <= candles[i - 1].close:
                return False
        return True

    def signal_exit(self, candles: list[Candle], i: int, params: dict,
                    entry_index: int) -> bool:
        window = int(params["window"])
        # Optional half-mean exit (research cycle #28, default off):
        # exit once the z-score has reverted to exit_z (e.g. -1.0,
        # halfway from the -2 entry threshold to the mean) instead of
        # waiting for a full return to the SMA.
        exit_z = params.get("exit_z")
        if exit_z is not None:
            z = self._zscore(candles, i, window)
            return z is not None and z >= float(exit_z)
        m = sma([c.close for c in candles[:i + 1]], window, i)
        return m is not None and candles[i].close >= m


# ---------------------------------------------------------------------------
# Strategy C: moving-average cross (baseline yardstick)
# ---------------------------------------------------------------------------

class MACross:
    """SMA(short) crosses above SMA(long) -> enter; crosses below -> exit.
    Deliberately naive: it is the measuring stick the other strategies
    must beat, not a candidate for deployment.
    """
    name = "C_ma_cross"
    intervals = ("15m", "1h")
    default_params = {"short": 10, "long": 30}
    grid = [{"short": s, "long": l} for (s, l) in ((5, 20), (10, 30), (20, 50))]
    exit_cfg = {"take_profit_pct": 0.08, "stop_loss_pct": 0.04,
                "volume_drop_exit": False, "volume_drop_ratio": 0.4}

    def _cross_up(self, candles: list[Candle], i: int, params: dict) -> bool:
        closes = [c.close for c in candles[:i + 1]]
        s_now = sma(closes, int(params["short"]), i)
        l_now = sma(closes, int(params["long"]), i)
        s_prev = sma(closes, int(params["short"]), i - 1)
        l_prev = sma(closes, int(params["long"]), i - 1)
        if None in (s_now, l_now, s_prev, l_prev):
            return False
        return s_prev <= l_prev and s_now > l_now

    def entry_signal(self, candles: list[Candle], i: int, params: dict) -> bool:
        if not self._cross_up(candles, i, params):
            return False
        # Optional trend filter (research cycle #2, default off so STEP 2
        # / live-v2 behaviour is unchanged): only enter while price is
        # above a longer SMA, i.e. don't buy MA crosses inside a downtrend.
        trend_window = int(params.get("trend_window", 0))
        if trend_window > 0:
            closes = [c.close for c in candles[:i + 1]]
            trend = sma(closes, trend_window, i)
            if trend is None or candles[i].close <= trend:
                return False
        return True

    def signal_exit(self, candles: list[Candle], i: int, params: dict,
                    entry_index: int) -> bool:
        closes = [c.close for c in candles[:i + 1]]
        s_now = sma(closes, int(params["short"]), i)
        l_now = sma(closes, int(params["long"]), i)
        s_prev = sma(closes, int(params["short"]), i - 1)
        l_prev = sma(closes, int(params["long"]), i - 1)
        if None in (s_now, l_now, s_prev, l_prev):
            return False
        return s_prev >= l_prev and s_now < l_now


# ---------------------------------------------------------------------------
# Strategy D (prototype, cycle #3): slow time-series trend, long/flat
# ---------------------------------------------------------------------------

class SlowTrend:
    """Enter on a close crossing above SMA(window), exit on crossing below.

    Prototype for research cycle #3 only: NOT in ALL_STRATEGIES, so the
    live runner and STEP 2 backtest defaults are unchanged. Intended for
    1h bars with window=168 (one week), per docs/prior_research.md #1
    (time-series momentum evidence is at daily-to-weekly horizons, where
    turnover -- and therefore the 20bp round-trip cost drag -- is low).
    No take-profit in practice (100%); a wide 20% stop is a catastrophe
    guard only, the trend flip is the real exit.
    """
    name = "D_slow_trend"
    default_params = {"window": 168}
    grid = [{"window": 168}]
    exit_cfg = {"take_profit_pct": 1.0, "stop_loss_pct": 0.20,
                "volume_drop_exit": False, "volume_drop_ratio": 0.4}

    def _cross(self, candles: list[Candle], i: int, params: dict):
        window = int(params["window"])
        if i < window:
            return None
        closes = [c.close for c in candles[:i + 1]]
        now = sma(closes, window, i)
        prev = sma(closes, window, i - 1)
        if now is None or prev is None:
            return None
        return closes[i - 1] <= prev, closes[i] > now

    def entry_signal(self, candles: list[Candle], i: int, params: dict) -> bool:
        cross = self._cross(candles, i, params)
        return bool(cross and cross[0] and cross[1])

    def signal_exit(self, candles: list[Candle], i: int, params: dict,
                    entry_index: int) -> bool:
        window = int(params["window"])
        if i < window:
            return False
        closes = [c.close for c in candles[:i + 1]]
        now = sma(closes, window, i)
        prev = sma(closes, window, i - 1)
        if now is None or prev is None:
            return False
        return closes[i - 1] >= prev and closes[i] < now


# ---------------------------------------------------------------------------
# Strategy D (cycle #4): slow daily time-series trend, vol-targeted
# ---------------------------------------------------------------------------

class DailyTrendMomentum:
    """Long/flat time-series momentum on DAILY bars (prior-research #1).

    Fixed formulation, chosen from the literature before validation
    (docs/prior_research.md §1.1/§2.1: time-series momentum evidence is
    at 2-4 week horizons; >1 month reverses; vol targeting is risk
    control, Moreira & Muir 2017; buy/hold hysteresis cuts turnover,
    Novy-Marx & Velikov 2016):

      * signal: trailing `lookback_days` (28) close-to-close return
      * enter long when it exceeds +1%, exit when it falls below -1%
        (hysteresis band; judged once per daily close, never intraday)
      * sizing: volatility targeting — fraction of balance =
        clamp(target_ann_vol / realised_ann_vol(20d), 0, max_fraction)
      * 20% catastrophe stop only; no take-profit; max hold 365 days

    The cycle #3 prototype failed because hourly cross judgement kept
    turnover high; this version judges once a day on daily bars, which
    is the actual literature horizon. NOT in ALL_STRATEGIES (STEP 2
    backtest defaults unchanged); the live runner wires it in only if
    cycle #4's pre-registered criteria pass.
    """
    name = "D_daily_trend"
    intervals = ("1d",)
    default_params = {"lookback_days": 28, "entry_threshold": 0.01,
                      "exit_threshold": -0.01, "vol_window": 20,
                      "target_ann_vol": 0.40, "max_fraction": 0.25}
    grid = [dict(default_params)]
    exit_cfg = {"take_profit_pct": 1.0, "stop_loss_pct": 0.20,
                "volume_drop_exit": False, "volume_drop_ratio": 0.4}

    def _trailing_return(self, candles, i, params):
        lb = int(params["lookback_days"])
        if i < lb or candles[i - lb].close <= 0:
            return None
        return candles[i].close / candles[i - lb].close - 1.0

    def entry_signal(self, candles: list[Candle], i: int, params: dict) -> bool:
        r = self._trailing_return(candles, i, params)
        return r is not None and r > float(params["entry_threshold"])

    def signal_exit(self, candles: list[Candle], i: int, params: dict,
                    entry_index: int) -> bool:
        r = self._trailing_return(candles, i, params)
        return r is not None and r < float(params["exit_threshold"])

    def sizing_fraction(self, candles: list[Candle], i: int,
                        params: dict) -> float:
        """Volatility-targeted position size as a fraction of balance."""
        window = int(params["vol_window"])
        if i < window:
            return 0.0
        rets = [math.log(candles[j].close / candles[j - 1].close)
                for j in range(i - window + 1, i + 1)
                if candles[j - 1].close > 0 and candles[j].close > 0]
        if len(rets) < 2:
            return 0.0
        ann_vol = _stdev(rets) * math.sqrt(365.0)
        if ann_vol <= 0:
            return float(params["max_fraction"])
        frac = float(params["target_ann_vol"]) / ann_vol
        return max(0.0, min(float(params["max_fraction"]), frac))


# ---------------------------------------------------------------------------
# Strategy E (cycle #6): multi-horizon daily trend, vol-targeted
# ---------------------------------------------------------------------------

class MultiHorizonTrend(DailyTrendMomentum):
    """Long/flat trend from AGREEMENT across horizons (cycle #6).

    D (cycle #4) uses a single 28-day lookback. Prior research points
    at aggregation instead: CTREND (Fieberg et al.) aggregates trend
    signals across horizons, and Dobrynskaya (2023) finds momentum at
    2-4 weeks reversing beyond ~1 month -- so horizons are fixed at
    7/14/28 days, all inside the evidenced window, chosen from the
    literature before validation (docs/prior_research.md §1.1/§2.1).

      * each horizon votes +1 if its trailing return > +1%, -1 if
        < -1%, else 0; score = sum of the three votes
      * enter long when score >= +2 (at least two horizons agree up
        and none strongly disagrees), exit when score <= -1
        (hysteresis: neutral scores hold the position)
      * sizing: volatility targeting inherited from D but with a
        lower target (30% vs 40%) and lower per-symbol cap (20% vs
        25%): cycle #5 measured D's single-account max DD at 39.1%
        (test), above its 30% halt line, because six correlated
        symbols at a 40% per-asset target stack into far more
        portfolio vol than 40%. E's sizing is the principled fix
        (portfolio vol, not per-asset vol, is what the halt sees);
        the values are fixed before validation, not tuned on it.
      * 20% catastrophe stop only; no take-profit; max hold 365 days

    NOT in ALL_STRATEGIES (STEP 2 defaults unchanged); the live runner
    wires it in only if cycle #6's pre-registered criteria pass.
    """
    name = "E_multi_horizon_trend"
    intervals = ("1d",)
    default_params = {"horizons_days": (7, 14, 28),
                      "vote_threshold": 0.01,
                      "entry_score": 2, "exit_score": -1,
                      "vol_window": 20,
                      "target_ann_vol": 0.30, "max_fraction": 0.20,
                      # Optional long-term regime filter (research cycle
                      # #8, default off so live-e1 behaviour is
                      # unchanged): when > 0, entries additionally
                      # require close > SMA(long_trend_window days).
                      "long_trend_window": 0,
                      # Optional drawdown taper (research cycle #9,
                      # default off): when dd_taper_threshold > 0 and
                      # account equity is at least that far below its
                      # running peak, new-entry notional is multiplied
                      # by dd_taper_factor. Applied by the portfolio
                      # backtest engine and the live runner (it needs
                      # account equity, which the strategy cannot see).
                      "dd_taper_threshold": 0.0,
                      "dd_taper_factor": 0.5}
    grid = [dict(default_params)]
    exit_cfg = {"take_profit_pct": 1.0, "stop_loss_pct": 0.20,
                "volume_drop_exit": False, "volume_drop_ratio": 0.4}

    def score(self, candles: list[Candle], i: int, params: dict):
        """Sum of horizon votes at bar i, or None during warmup."""
        thr = float(params["vote_threshold"])
        total = 0
        for lb in params["horizons_days"]:
            lb = int(lb)
            if i < lb or candles[i - lb].close <= 0:
                return None
            r = candles[i].close / candles[i - lb].close - 1.0
            if r > thr:
                total += 1
            elif r < -thr:
                total -= 1
        return total

    def entry_signal(self, candles: list[Candle], i: int, params: dict) -> bool:
        s = self.score(candles, i, params)
        if s is None or s < int(params["entry_score"]):
            return False
        window = int(params.get("long_trend_window", 0) or 0)
        if window > 0:
            if i < window - 1:
                return False
            long_sma = _mean([c.close
                              for c in candles[i - window + 1:i + 1]])
            if candles[i].close <= long_sma:
                return False
        return True

    def signal_exit(self, candles: list[Candle], i: int, params: dict,
                    entry_index: int) -> bool:
        s = self.score(candles, i, params)
        return s is not None and s <= int(params["exit_score"])


ALL_STRATEGIES = [MomentumBreakout(), MeanReversion(), MACross()]
