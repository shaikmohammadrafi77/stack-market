"""Validated rules-based trading system: Turtle, mean reversion, momentum,
regime, multi-timeframe confirmation, stops/exits, reward-to-risk, decision.

Original rules are preserved exactly as specified. Missing evidence is never a
vote, and every output separates observed facts from unavailable inputs.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr, directional_movement, ema, rsi, volume_sma
from app.services.analysis.position_sizing import (
    ContractSpec,
    open_portfolio_risk,
    size_position,
)
from app.services.analysis.structure import structure_state
from app.services.analysis.timeframes import (
    INTRADAY_MINUTES,
    TIMEFRAME_LABELS,
    annotate_candle_state,
    validate_ohlcv,
)

BUY_CANDIDATE = "BUY CANDIDATE"
SELL_CANDIDATE = "SELL CANDIDATE"
NO_TRADE = "NO TRADE"
DATA_UNAVAILABLE = "DATA UNAVAILABLE"
SIGNAL_INVALIDATED = "SIGNAL INVALIDATED"

TRENDING = "TRENDING"
RANGING = "RANGING"
TRANSITION = "TRANSITION / UNCERTAIN"

MIN_RR = 2.0


def _r(value: Any, digits: int = 4) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, digits) if math.isfinite(number) else None


def _now(now: datetime | None) -> datetime:
    value = now or datetime.now(UTC)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


# ---------------------------------------------------------------------------
# Frame preparation: completed candles only for signals
# ---------------------------------------------------------------------------
def prepare_frame(
    df: pd.DataFrame,
    *,
    timeframe: str = "1D",
    market_open: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return validated candles with an explicit completed/forming split."""
    frame = validate_ohlcv(df)
    annotated = annotate_candle_state(
        frame,
        timeframe,
        now=pd.Timestamp(_now(now)),
        market_open=market_open,
    )
    completed = annotated[annotated["completed"]].reset_index(drop=True)
    forming = annotated[~annotated["completed"]].reset_index(drop=True)
    return {
        "frame": annotated,
        "completed": completed,
        "forming": forming,
        "last_completed_timestamp": (
            pd.Timestamp(completed["timestamp"].iloc[-1]).isoformat()
            if len(completed)
            else None
        ),
        "forming_timestamp": (
            pd.Timestamp(forming["timestamp"].iloc[-1]).isoformat()
            if len(forming)
            else None
        ),
        "note": "Signals use completed candles only; the forming candle is excluded.",
    }


# ---------------------------------------------------------------------------
# Indicators (reuse existing validated primitives)
# ---------------------------------------------------------------------------
def bollinger_bands(close: pd.Series, period: int = 20, deviations: float = 2.0) -> pd.DataFrame:
    """Bollinger Bands using population standard deviation (ddof=0)."""
    middle = close.rolling(period, min_periods=period).mean()
    std = close.rolling(period, min_periods=period).std(ddof=0)
    return pd.DataFrame(
        {"middle": middle, "upper": middle + deviations * std, "lower": middle - deviations * std}
    )


def z_score(close: pd.Series, period: int = 20) -> pd.Series:
    mean = close.rolling(period, min_periods=period).mean()
    std = close.rolling(period, min_periods=period).std(ddof=0)
    return (close - mean) / std.replace(0.0, np.nan)


def on_balance_volume(close: pd.Series, volume: pd.Series) -> pd.Series:
    direction = np.sign(close.diff()).fillna(0.0)
    return (direction * volume.fillna(0.0)).cumsum()


def volume_reliability(df: pd.DataFrame, *, instrument_type: str = "stock") -> dict[str, Any]:
    """An index has no single traded volume; never treat it as a confirmation."""
    if instrument_type == "index":
        return {
            "reliable": False,
            "reason": (
                "Index values aggregate constituents and have no single traded volume. "
                "Use the futures or ETF contract's genuine volume instead."
            ),
        }
    if df is None or "volume" not in df or df["volume"].isna().all():
        return {"reliable": False, "reason": "Volume is unavailable."}
    volume = df["volume"].astype(float)
    if float(volume.tail(20).sum()) <= 0 or volume.tail(20).nunique() <= 1:
        return {
            "reliable": False,
            "reason": "Volume is zero or constant; it is not genuine traded volume.",
        }
    return {"reliable": True, "reason": "Volume varies and is non-zero."}


def ema_trend_filter(close: pd.Series, *, period: int = 200, slope_lookback: int = 20) -> dict[str, Any]:
    line = ema(close, period)
    slope = (line - line.shift(slope_lookback)) / line.shift(slope_lookback) * 100.0
    value = _r(line.iloc[-1]) if line.notna().any() else None
    slope_value = _r(slope.iloc[-1], 4) if slope.notna().any() else None
    if value is None or slope_value is None:
        direction = "unavailable"
    elif slope_value > 0:
        direction = "up"
    elif slope_value < 0:
        direction = "down"
    else:
        direction = "flat"
    return {
        "period": period,
        "ema": value,
        "slope_lookback": slope_lookback,
        "slope_pct": slope_value,
        "direction": direction,
    }


# ---------------------------------------------------------------------------
# Regime engine (ADX 14: >25 trending, <20 ranging, else transition)
# ---------------------------------------------------------------------------
def classify_adx(adx_value: float | None) -> dict[str, Any]:
    if adx_value is None or not math.isfinite(float(adx_value)):
        return {
            "classification": "UNAVAILABLE",
            "label": "UNAVAILABLE",
            "reason": "ADX is unavailable (insufficient history).",
        }
    value = float(adx_value)
    if value > 25:
        return {"classification": TRENDING, "label": "Trending", "reason": "ADX > 25"}
    if value < 20:
        return {"classification": RANGING, "label": "Ranging", "reason": "ADX < 20"}
    return {
        "classification": TRANSITION,
        "label": "Transition / uncertain",
        "reason": "20 <= ADX <= 25; no trend or range classification is forced.",
    }


def market_regime(
    df: pd.DataFrame,
    *,
    timeframe: str = "1D",
    market_open: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    prepared = prepare_frame(df, timeframe=timeframe, market_open=market_open, now=now)
    frame = prepared["completed"]
    base = {
        "timeframe": timeframe,
        "label": TIMEFRAME_LABELS.get(timeframe, timeframe),
        "data_timestamp": prepared["last_completed_timestamp"],
        "macro_regime": {
            "status": "MACRO REGIME UNAVAILABLE",
            "reason": "No genuine growth/inflation series was supplied; no Dalio quadrant is invented.",
        },
        "reflexivity": {
            "status": "PRICE_ONLY",
            "reason": (
                "Price structure alone is shown. Reflexivity requires documented fundamental "
                "or flow information, which is not available here."
            ),
        },
    }
    if len(frame) < 15:
        return {**base, "status": "unavailable", "adx": None, "plus_di": None, "minus_di": None}
    movement = directional_movement(frame, 14)
    adx_value = _r(movement["adx"].iloc[-1], 2)
    regime = classify_adx(adx_value)
    trend = ema_trend_filter(frame["close"], period=200, slope_lookback=20)
    return {
        **base,
        "status": "ok",
        "adx": adx_value,
        "plus_di": _r(movement["plus_di"].iloc[-1], 2),
        "minus_di": _r(movement["minus_di"].iloc[-1], 2),
        "ema200": trend["ema"],
        "ema200_slope_pct": trend["slope_pct"],
        "ema200_direction": trend["direction"],
        "regime": regime["classification"],
        "regime_label": regime["label"],
        "regime_reason": regime["reason"],
        "trend_direction": (
            "up"
            if (movement["plus_di"].iloc[-1] > movement["minus_di"].iloc[-1])
            and trend["direction"] == "up"
            else "down"
            if (movement["minus_di"].iloc[-1] > movement["plus_di"].iloc[-1])
            and trend["direction"] == "down"
            else "mixed"
        ),
    }


# ---------------------------------------------------------------------------
# Turtle trend following: System 1 (20) and System 2 (55) kept separate
# ---------------------------------------------------------------------------
def turtle_system(
    df: pd.DataFrame,
    *,
    timeframe: str = "1D",
    market_open: bool = False,
    now: datetime | None = None,
    ema_period: int = 200,
) -> dict[str, Any]:
    prepared = prepare_frame(df, timeframe=timeframe, market_open=market_open, now=now)
    frame = prepared["completed"]
    trend = ema_trend_filter(frame["close"], period=ema_period, slope_lookback=20) if len(frame) else {
        "direction": "unavailable",
        "ema": None,
        "slope_pct": None,
    }
    result: dict[str, Any] = {
        "timeframe": timeframe,
        "data_timestamp": prepared["last_completed_timestamp"],
        "forming_candle_excluded": prepared["forming_timestamp"],
        "trend_filter": trend,
        "system_1": {"status": "unavailable", "window": 20},
        "system_2": {"status": "unavailable", "window": 55},
        "long_signal": False,
        "short_signal": False,
        "reasons": [],
        "rules_preserved": [
            "System 1: 20-bar high/low breakout.",
            "System 2: 55-bar high/low breakout.",
            "Higher-timeframe filter: EMA slope direction.",
            "The current forming candle is excluded.",
        ],
    }
    if len(frame) < 21:
        result["reasons"].append("Need at least 21 completed bars for System 1.")
        return result

    close = float(frame["close"].iloc[-1])
    high = frame["high"]
    low = frame["low"]

    def system(window: int) -> dict[str, Any]:
        if len(frame) < window + 1:
            return {
                "status": "unavailable",
                "window": window,
                "reason": f"Need {window + 1} completed bars; got {len(frame)}.",
            }
        prior_high = float(high.iloc[-window - 1 : -1].max())
        prior_low = float(low.iloc[-window - 1 : -1].min())
        return {
            "status": "ok",
            "window": window,
            "long_breakout_level": _r(prior_high, 2),
            "short_breakout_level": _r(prior_low, 2),
            "long_breakout": bool(close > prior_high),
            "short_breakout": bool(close < prior_low),
            "close": _r(close, 2),
            "timestamp": prepared["last_completed_timestamp"],
            "calculation": f"max(high[-{window + 1}:-1]) / min(low[-{window + 1}:-1])",
        }

    system_1 = system(20)
    system_2 = system(55)
    result["system_1"] = system_1
    result["system_2"] = system_2

    long_break = bool(system_1.get("long_breakout") or system_2.get("long_breakout"))
    short_break = bool(system_1.get("short_breakout") or system_2.get("short_breakout"))
    filter_up = trend["direction"] == "up"
    filter_down = trend["direction"] == "down"
    result["long_signal"] = bool(long_break and filter_up)
    result["short_signal"] = bool(short_break and filter_down)
    if long_break and not filter_up:
        result["reasons"].append("Long breakout blocked: EMA trend filter is not up.")
    if short_break and not filter_down:
        result["reasons"].append("Short breakout blocked: EMA trend filter is not down.")
    if not long_break and not short_break:
        result["reasons"].append("No 20-bar or 55-bar breakout on the last completed candle.")
    return result


# ---------------------------------------------------------------------------
# Mean reversion
# ---------------------------------------------------------------------------
def mean_reversion_signal(
    df: pd.DataFrame,
    *,
    regime: str | None,
    timeframe: str = "1D",
    market_open: bool = False,
    now: datetime | None = None,
    period: int = 20,
    deviations: float = 2.0,
) -> dict[str, Any]:
    prepared = prepare_frame(df, timeframe=timeframe, market_open=market_open, now=now)
    frame = prepared["completed"]
    result: dict[str, Any] = {
        "timeframe": timeframe,
        "data_timestamp": prepared["last_completed_timestamp"],
        "engine": "mean_reversion",
        "status": "inactive",
        "long": False,
        "short": False,
        "conditions": {},
        "reasons": [],
        "rules_preserved": [
            "Long: RSI(2) < 10, close above lower Bollinger Band, ranging regime, z-score < -2.",
            "Short: RSI(2) > 90, close below upper Bollinger Band, ranging regime, z-score > +2.",
            "Mean reversion is never activated in a trending regime.",
        ],
    }
    if len(frame) < period + 2:
        result["status"] = "unavailable"
        result["reasons"].append(f"Need at least {period + 2} completed bars.")
        return result

    close = frame["close"]
    rsi2 = rsi(close, 2)
    bands = bollinger_bands(close, period, deviations)
    z = z_score(close, period)
    price = float(close.iloc[-1])
    rsi_value = _r(rsi2.iloc[-1], 2)
    z_value = _r(z.iloc[-1], 2)
    lower = _r(bands["lower"].iloc[-1], 2)
    upper = _r(bands["upper"].iloc[-1], 2)
    middle = _r(bands["middle"].iloc[-1], 2)

    conditions = {
        "regime_ranging": regime == RANGING,
        "long": {
            "rsi2_below_10": None if rsi_value is None else bool(rsi_value < 10),
            "close_above_lower_band": None
            if lower is None
            else bool(price > float(lower)),
            "zscore_below_minus_2": None if z_value is None else bool(z_value < -2),
        },
        "short": {
            "rsi2_above_90": None if rsi_value is None else bool(rsi_value > 90),
            "close_below_upper_band": None
            if upper is None
            else bool(price < float(upper)),
            "zscore_above_plus_2": None if z_value is None else bool(z_value > 2),
        },
    }
    result["conditions"] = conditions
    result["values"] = {
        "close": _r(price, 2),
        "rsi2": rsi_value,
        "bollinger_middle": middle,
        "bollinger_upper": upper,
        "bollinger_lower": lower,
        "zscore": z_value,
    }
    # With one shared 20-period standard deviation, close > lower band implies
    # z > -2 (and close < upper band implies z < +2). The strict rule is kept;
    # the conflict is reported rather than silently relaxed.
    result["structural_conflict"] = {
        "long": "close above the lower band and z < -2 cannot both hold with the same std.",
        "short": "close below the upper band and z > +2 cannot both hold with the same std.",
        "resolution": (
            "The owner must decide whether to relax the z threshold or require a close "
            "below the band. Neither is applied automatically."
        ),
    }
    if regime != RANGING:
        result["reasons"].append(
            f"Regime is {regime or 'UNAVAILABLE'}; mean reversion requires RANGING and is not activated."
        )
        return result

    long_ok = all(value is True for value in conditions["long"].values())
    short_ok = all(value is True for value in conditions["short"].values())
    result["long"] = bool(long_ok)
    result["short"] = bool(short_ok)
    result["status"] = "active" if (long_ok or short_ok) else "inactive"
    if not long_ok and not short_ok:
        result["reasons"].append(
            "No completed mean-reversion condition set was satisfied. "
            "The strict long/short condition pairs are mutually exclusive as written."
        )
    return result


# ---------------------------------------------------------------------------
# Momentum / breakout
# ---------------------------------------------------------------------------
def momentum_breakout_signal(
    df: pd.DataFrame,
    *,
    instrument_type: str = "stock",
    timeframe: str = "1D",
    market_open: bool = False,
    now: datetime | None = None,
    swing_lookback: int = 10,
) -> dict[str, Any]:
    prepared = prepare_frame(df, timeframe=timeframe, market_open=market_open, now=now)
    frame = prepared["completed"]
    reliability = volume_reliability(frame, instrument_type=instrument_type)
    result: dict[str, Any] = {
        "timeframe": timeframe,
        "data_timestamp": prepared["last_completed_timestamp"],
        "engine": "momentum_breakout",
        "status": "unavailable",
        "long": False,
        "short": False,
        "volume_reliability": reliability,
        "conditions": {},
        "reasons": [],
        "rules_preserved": [
            "Long: break above a prior swing high, volume > 1.5x 20-bar average, rising OBV.",
            "Short: break below a prior swing low, volume > 1.5x average, bearish confirmation.",
            "Missing or unreliable volume is UNVERIFIABLE, never confirmation.",
        ],
    }
    if len(frame) < swing_lookback + 21:
        result["reasons"].append(f"Need at least {swing_lookback + 21} completed bars.")
        return result

    close = frame["close"]
    volume = frame["volume"]
    price = float(close.iloc[-1])
    prior_swing_high = float(frame["high"].iloc[-swing_lookback - 1 : -1].max())
    prior_swing_low = float(frame["low"].iloc[-swing_lookback - 1 : -1].min())
    average = volume_sma(volume, 20)
    average_value = float(average.iloc[-1]) if average.notna().any() else None
    volume_ratio = (
        _r(float(volume.iloc[-1]) / average_value, 4)
        if average_value and average_value > 0
        else None
    )
    obv_series = on_balance_volume(close, volume)
    obv_rising = bool(len(obv_series) >= 6 and obv_series.iloc[-1] > obv_series.iloc[-6])
    obv_falling = bool(len(obv_series) >= 6 and obv_series.iloc[-1] < obv_series.iloc[-6])
    result["values"] = {
        "close": _r(price, 2),
        "prior_swing_high": _r(prior_swing_high, 2),
        "prior_swing_low": _r(prior_swing_low, 2),
        "volume_ratio": volume_ratio,
        "obv": _r(obv_series.iloc[-1], 2),
        "obv_rising": obv_rising,
        "obv_falling": obv_falling,
    }
    result["conditions"] = {
        "long": {
            "above_prior_swing_high": bool(price > prior_swing_high),
            "volume_above_1_5x": None if volume_ratio is None else bool(volume_ratio > 1.5),
            "obv_rising": obv_rising,
        },
        "short": {
            "below_prior_swing_low": bool(price < prior_swing_low),
            "volume_above_1_5x": None if volume_ratio is None else bool(volume_ratio > 1.5),
            "obv_falling": obv_falling,
        },
    }
    if not reliability["reliable"]:
        result["status"] = "unverifiable"
        result["reasons"].append(reliability["reason"])
        return result

    long_ok = all(value is True for value in result["conditions"]["long"].values())
    short_ok = all(value is True for value in result["conditions"]["short"].values())
    result["long"] = bool(long_ok)
    result["short"] = bool(short_ok)
    result["status"] = "active" if (long_ok or short_ok) else "inactive"
    if not long_ok and not short_ok:
        result["reasons"].append("No completed momentum-breakout condition set was satisfied.")
    return result


# ---------------------------------------------------------------------------
# Stops, exits, pyramiding
# ---------------------------------------------------------------------------
def stop_and_exit_plan(
    *,
    entry: float,
    atr_value: float | None,
    direction: str,
    engine: str,
    system: int = 1,
    target: float | None = None,
    current_stop: float | None = None,
    bars_held: int = 0,
    mfe_atr: float = 0.0,
    turtle_exit_level: float | None = None,
) -> dict[str, Any]:
    """Audit stop placement. A stop may only move in the profit direction."""
    side = direction.lower()
    reasons: list[str] = []
    if atr_value is None or not math.isfinite(float(atr_value)) or float(atr_value) <= 0:
        return {"available": False, "reasons": ["ATR is unavailable; no stop can be calculated."]}
    atr_value = float(atr_value)
    multiplier = 2.0 if engine in {"turtle", "trend"} else 1.5
    initial_stop = (
        entry - multiplier * atr_value if side == "long" else entry + multiplier * atr_value
    )
    stop = initial_stop
    widened = False
    if current_stop is not None:
        if side == "long" and current_stop < initial_stop:
            widened = True
            reasons.append("Requested stop would widen risk; rejected. Never widen a stop.")
        elif side == "short" and current_stop > initial_stop:
            widened = True
            reasons.append("Requested stop would widen risk; rejected. Never widen a stop.")
        else:
            stop = current_stop

    time_stop = bool(bars_held >= 5 and mfe_atr < 1.0)
    pyramiding_allowed = bool(mfe_atr >= 1.0)
    turtle_exit_rule = (
        f"System {system}: exit on the {10 if system == 1 else 20}-bar opposite extreme."
    )
    return {
        "available": True,
        "engine": engine,
        "system": system,
        "direction": side,
        "atr_multiplier": multiplier,
        "atr": _r(atr_value, 2),
        "initial_stop": _r(initial_stop, 2),
        "effective_stop": _r(stop, 2),
        "risk_per_unit": _r(abs(entry - stop), 2),
        "target": _r(target, 2),
        "turtle_exit": turtle_exit_rule,
        "turtle_exit_level": _r(turtle_exit_level, 2),
        "time_stop": {
            "triggered": time_stop,
            "rule": "Close when the trade has not moved 1 ATR in favour within 5 bars.",
            "bars_held": bars_held,
            "mfe_atr": mfe_atr,
        },
        "pyramiding": {
            "allowed": pyramiding_allowed,
            "rule": "Add only to a winning position after a 1 ATR favourable move.",
            "averaging_down": False,
        },
        "stop_widened": widened,
        "reasons": reasons,
    }


# ---------------------------------------------------------------------------
# Reward-to-risk
# ---------------------------------------------------------------------------
def reward_to_risk(
    *,
    entry: float | None,
    stop: float | None,
    target: float | None,
    direction: str,
) -> dict[str, Any]:
    reasons: list[str] = []
    if entry is None or stop is None or target is None:
        reasons.append("Entry, stop-loss and target are all required.")
        return {"available": False, "accepted": False, "reasons": reasons}
    entry, stop, target = float(entry), float(stop), float(target)
    side = direction.lower()
    if side == "long":
        risk = entry - stop
        reward = target - entry
        if risk <= 0:
            reasons.append("Long stop-loss must be below entry.")
        if reward <= 0:
            reasons.append("Long target must be above entry.")
    elif side == "short":
        risk = stop - entry
        reward = entry - target
        if risk <= 0:
            reasons.append("Short stop-loss must be above entry.")
        if reward <= 0:
            reasons.append("Short target must be below entry.")
    else:
        return {"available": False, "accepted": False, "reasons": ["Direction must be long or short."]}
    if reasons:
        return {"available": False, "accepted": False, "reasons": reasons}
    ratio = reward / risk
    accepted = ratio >= MIN_RR
    if not accepted:
        reasons.append(f"Reward-to-risk {ratio:.2f} is below the required {MIN_RR:.1f}:1.")
    return {
        "available": True,
        "accepted": bool(accepted),
        "direction": side,
        "entry": _r(entry, 2),
        "stop": _r(stop, 2),
        "target": _r(target, 2),
        "risk": _r(risk, 2),
        "reward": _r(reward, 2),
        "reward_to_risk": _r(ratio, 4),
        "display": f"{ratio:.2f}:1",
        "minimum_required": MIN_RR,
        "reasons": reasons,
        "note": "The ratio is never rounded into validity.",
    }


# ---------------------------------------------------------------------------
# Two-of-three confirmation and final decision
# ---------------------------------------------------------------------------
def confirm_two_of_three(
    *,
    turtle: dict[str, Any],
    mean_reversion: dict[str, Any],
    momentum: dict[str, Any],
) -> dict[str, Any]:
    engines = {
        "turtle_trend": {
            "status": "long"
            if turtle.get("long_signal")
            else "short"
            if turtle.get("short_signal")
            else "inactive",
            "reason": "; ".join(turtle.get("reasons") or []) or "No breakout signal.",
        },
        "mean_reversion": {
            "status": "long"
            if mean_reversion.get("long")
            else "short"
            if mean_reversion.get("short")
            else "unverifiable"
            if mean_reversion.get("status") == "unavailable"
            else "inactive",
            "reason": "; ".join(mean_reversion.get("reasons") or [])
            or "No completed condition set.",
        },
        "momentum_breakout": {
            "status": "unverifiable"
            if momentum.get("status") == "unverifiable"
            else "long"
            if momentum.get("long")
            else "short"
            if momentum.get("short")
            else "inactive",
            "reason": "; ".join(momentum.get("reasons") or []) or "No completed condition set.",
        },
    }
    long_votes = [name for name, item in engines.items() if item["status"] == "long"]
    short_votes = [name for name, item in engines.items() if item["status"] == "short"]
    unverifiable = [name for name, item in engines.items() if item["status"] == "unverifiable"]
    if len(long_votes) >= 2:
        direction = "long"
        decision = BUY_CANDIDATE
    elif len(short_votes) >= 2:
        direction = "short"
        decision = SELL_CANDIDATE
    else:
        direction = None
        decision = NO_TRADE
    return {
        "engines": engines,
        "long_votes": long_votes,
        "short_votes": short_votes,
        "unverifiable": unverifiable,
        "long_vote_count": len(long_votes),
        "short_vote_count": len(short_votes),
        "minimum_votes": 2,
        "direction": direction,
        "decision": decision,
        "note": "Missing evidence is never counted as a successful vote.",
    }


def evaluate_signal(
    *,
    ticker: str,
    timeframe: str,
    turtle: dict[str, Any],
    mean_reversion: dict[str, Any],
    momentum: dict[str, Any],
    regime: dict[str, Any],
    data_status: str,
    atr_value: float | None,
    equity: float | None = None,
    risk_pct: float = 1.0,
    open_risk: float = 0.0,
    max_concurrent_risk_pct: float = 2.0,
    instrument_type: str = "stock",
    contract: ContractSpec | None = None,
) -> dict[str, Any]:
    """Full decision with explicit confirmed / rejected / unverifiable engines."""
    votes = confirm_two_of_three(
        turtle=turtle, mean_reversion=mean_reversion, momentum=momentum
    )
    base: dict[str, Any] = {
        "ticker": ticker,
        "timeframe": timeframe,
        "instrument_type": instrument_type,
        "regime": regime,
        "data_quality_status": data_status,
        "engines": votes["engines"],
        "long_votes": votes["long_votes"],
        "short_votes": votes["short_votes"],
        "unverifiable_engines": votes["unverifiable"],
        "long_vote_count": votes["long_vote_count"],
        "short_vote_count": votes["short_vote_count"],
        "direction": votes["direction"],
        "decision": votes["decision"],
        "reasons": [],
        "risk": None,
        "reward_to_risk": None,
        "position_sizing": None,
        "stop_plan": None,
        "confidence": None,
        "confidence_status": "uncalibrated",
        "note": "NO TRADE is a valid final decision.",
    }
    acceptable_status = {"LIVE", "DELAYED"} if timeframe in {"1D", "1W", "1MO"} else {"LIVE"}
    if data_status not in acceptable_status:
        base["decision"] = DATA_UNAVAILABLE
        base["reasons"].append(
            f"Data quality is {data_status}; it is not reliable enough for this timeframe."
        )
        return base

    if base["decision"] == NO_TRADE:
        base["reasons"].append(
            f"Only {max(votes['long_vote_count'], votes['short_vote_count'])} engine(s) confirmed; 2 are required."
        )
        if votes["unverifiable"]:
            base["reasons"].append(
                "Unverifiable engines (not counted): " + ", ".join(votes["unverifiable"]) + "."
            )
        return base

    direction = votes["direction"]
    entry = (
        turtle.get("system_1", {}).get("close")
        or momentum.get("values", {}).get("close")
        or mean_reversion.get("values", {}).get("close")
    )
    if entry is None:
        base["decision"] = NO_TRADE
        base["reasons"].append("Entry price is unavailable; no trade can be constructed.")
        return base
    stop_plan = stop_and_exit_plan(
        entry=float(entry),
        atr_value=atr_value,
        direction=direction,
        engine="turtle" if "turtle_trend" in (votes["long_votes"] + votes["short_votes"]) else "mean_reversion",
        system=1,
    )
    base["stop_plan"] = stop_plan
    if not stop_plan.get("available"):
        base["decision"] = NO_TRADE
        base["reasons"].extend(stop_plan.get("reasons") or [])
        return base
    stop = float(stop_plan["effective_stop"])
    risk = abs(float(entry) - stop)
    target = float(entry) + 2.0 * risk if direction == "long" else float(entry) - 2.0 * risk
    rr = reward_to_risk(entry=float(entry), stop=stop, target=target, direction=direction)
    base["reward_to_risk"] = rr
    if not rr.get("accepted"):
        base["decision"] = NO_TRADE
        base["reasons"].extend(rr.get("reasons") or [])
        return base

    sizing = None
    if equity is not None:
        sizing = size_position(
            equity=float(equity),
            risk_pct=float(risk_pct),
            entry=float(entry),
            stop=stop,
            direction=direction,
            spec=contract,
            available_capital=float(equity) if contract is None else None,
        )
    base["position_sizing"] = sizing
    proposed = float(sizing.get("estimated_max_loss") or 0.0) if sizing else 0.0
    portfolio = open_portfolio_risk(
        equity=float(equity or 0.0),
        open_positions=[{"max_loss": open_risk}] if open_risk else [],
        proposed_max_loss=proposed,
        max_concurrent_risk_pct=max_concurrent_risk_pct,
    )
    base["risk"] = portfolio
    if equity is not None and sizing is not None and not sizing.get("available"):
        base["decision"] = NO_TRADE
        base["reasons"].extend(sizing.get("reasons") or [])
        return base
    if not portfolio.get("accepted", True):
        base["decision"] = NO_TRADE
        base["reasons"].extend(portfolio.get("reasons") or [])
        return base
    base["reasons"].append(
        f"{base['decision']}: {len(votes['long_votes'] if direction == 'long' else votes['short_votes'])} "
        f"engines confirmed, R:R {rr['display']}, risk checks passed."
    )
    return base


# ---------------------------------------------------------------------------
# Independent multi-timeframe report (no misleading single score)
# ---------------------------------------------------------------------------
MTF_KEYS = ("1MO", "1W", "1D", "1H", "15M", "5M", "1MIN")


def multi_timeframe_report(
    frames: dict[str, pd.DataFrame],
    *,
    instrument_type: str = "stock",
    decision_timeframe: str = "1D",
    data_status: str | None = None,
    equity: float | None = None,
    risk_pct: float = 1.0,
    open_risk: float = 0.0,
    max_concurrent_risk_pct: float = 2.0,
    contract: ContractSpec | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    rows: dict[str, Any] = {}
    for key in MTF_KEYS:
        frame = frames.get(key)
        if frame is None or len(frame) < 15:
            rows[key] = {
                "timeframe": key,
                "label": TIMEFRAME_LABELS.get(key, key),
                "status": "unavailable",
                "reason": "Insufficient candles for an independent view.",
            }
            continue
        regime = market_regime(frame, timeframe=key, now=now)
        try:
            structure = structure_state(frame)
        except Exception:  # noqa: BLE001 - short frames are reported, not filled
            structure = {"trend": "unknown", "label": "Insufficient confirmed swings"}
        turtle = turtle_system(frame, timeframe=key, now=now)
        mean = mean_reversion_signal(frame, regime=regime.get("regime"), timeframe=key, now=now)
        momentum = momentum_breakout_signal(
            frame, instrument_type=instrument_type, timeframe=key, now=now
        )
        rows[key] = {
            "timeframe": key,
            "label": TIMEFRAME_LABELS.get(key, key),
            "status": "ok",
            "independent_direction": structure.get("trend"),
            "structure_label": structure.get("label"),
            "regime": regime.get("regime"),
            "adx": regime.get("adx"),
            "plus_di": regime.get("plus_di"),
            "minus_di": regime.get("minus_di"),
            "ema200": regime.get("ema200"),
            "ema200_slope_pct": regime.get("ema200_slope_pct"),
            "trend_direction": regime.get("trend_direction"),
            "data_timestamp": regime.get("data_timestamp"),
            "engines": {
                "turtle": {
                    "long": turtle.get("long_signal"),
                    "short": turtle.get("short_signal"),
                    "system_1": turtle.get("system_1"),
                    "system_2": turtle.get("system_2"),
                },
                "mean_reversion": {
                    "status": mean.get("status"),
                    "long": mean.get("long"),
                    "short": mean.get("short"),
                },
                "momentum": {
                    "status": momentum.get("status"),
                    "long": momentum.get("long"),
                    "short": momentum.get("short"),
                    "volume_reliability": momentum.get("volume_reliability"),
                },
            },
        }

    primary = frames.get(decision_timeframe)
    if primary is None or len(primary) < 21:
        decision = {
            "decision": DATA_UNAVAILABLE,
            "reasons": [f"No sufficient data for the decision timeframe {decision_timeframe}."],
        }
    else:
        regime = market_regime(primary, timeframe=decision_timeframe, now=now)
        turtle = turtle_system(primary, timeframe=decision_timeframe, now=now)
        mean = mean_reversion_signal(
            primary, regime=regime.get("regime"), timeframe=decision_timeframe, now=now
        )
        momentum = momentum_breakout_signal(
            primary,
            instrument_type=instrument_type,
            timeframe=decision_timeframe,
            now=now,
        )
        atr_series = atr(primary, 14).dropna()
        effective_status = data_status or (
            "DELAYED" if decision_timeframe in {"1D", "1W", "1MO"} else "UNAVAILABLE"
        )
        decision = evaluate_signal(
            ticker="",
            timeframe=decision_timeframe,
            turtle=turtle,
            mean_reversion=mean,
            momentum=momentum,
            regime=regime,
            data_status=effective_status,
            atr_value=float(atr_series.iloc[-1]) if len(atr_series) else None,
            instrument_type=instrument_type,
            equity=equity,
            risk_pct=risk_pct,
            open_risk=open_risk,
            max_concurrent_risk_pct=max_concurrent_risk_pct,
            contract=contract,
        )
    return {
        "timeframes": rows,
        "decision_timeframe": decision_timeframe,
        "decision": decision,
        "note": (
            "Each timeframe is shown independently. They are not merged into one "
            "bullish/bearish score; conflicting timeframes can yield NO TRADE."
        ),
    }
