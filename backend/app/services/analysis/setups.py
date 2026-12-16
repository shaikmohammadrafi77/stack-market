"""5-minute setup identification with explicit risk levels.

A setup is a hypothesis. The decision engine decides whether it is permitted.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr, ema, macd, rsi, sma, volume_sma
from app.services.analysis.structure import (
    detect_breakout,
    nearest_level,
    pct_distance,
    support_resistance,
)
from app.services.analysis.timeframes import validate_ohlcv

MIN_SETUP_BARS = 60


def _safe(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def identify_setups(
    df: pd.DataFrame,
    *,
    higher_timeframe_bias: str = "neutral",
    support_levels: list[float] | None = None,
    resistance_levels: list[float] | None = None,
    min_rr: float = 1.5,
    atr_multiplier: float = 1.5,
    expiry_bars: int = 6,
    bar_status: str = "closed",
) -> dict[str, Any]:
    frame = validate_ohlcv(df)
    if len(frame) < MIN_SETUP_BARS:
        return {
            "available": False,
            "reason": f"Need at least {MIN_SETUP_BARS} five-minute bars; got {len(frame)}.",
            "setups": [],
            "best": None,
            "higher_timeframe_bias": higher_timeframe_bias,
        }

    close = frame["close"]
    high = frame["high"]
    low = frame["low"]
    volume = frame["volume"]
    ema20 = ema(close, 20)
    ema50 = ema(close, 50)
    sma50 = sma(close, 50)
    rsi14 = rsi(close, 14)
    atr14 = atr(frame, 14)
    macd_hist = macd(close)["histogram"]
    vol_avg = volume_sma(volume, 20)

    i = len(frame) - 1
    last_close = float(close.iloc[i])
    last_open = float(frame["open"].iloc[i])
    last_high = float(high.iloc[i])
    last_low = float(low.iloc[i])
    atr_value = _safe(atr14.iloc[i]) or last_close * 0.005
    volume_ratio = (
        float(volume.iloc[i] / vol_avg.iloc[i])
        if _safe(vol_avg.iloc[i]) and float(vol_avg.iloc[i]) > 0
        else None
    )
    momentum = _safe(macd_hist.iloc[i])
    rsi_value = _safe(rsi14.iloc[i])

    levels = support_resistance(frame)
    supports = support_levels if support_levels is not None else levels["supports"]
    resistances = resistance_levels if resistance_levels is not None else levels["resistances"]
    support = nearest_level(last_close, supports, side="support")
    resistance = nearest_level(last_close, resistances, side="resistance")

    recent_low = float(low.iloc[-10:].min())
    recent_high = float(high.iloc[-10:].max())
    higher_lows = bool(len(low) >= 3 and low.iloc[-1] > low.iloc[-2] > low.iloc[-3])
    lower_highs = bool(len(high) >= 3 and high.iloc[-1] < high.iloc[-2] < high.iloc[-3])
    body = abs(last_close - last_open)
    lower_shadow = min(last_open, last_close) - last_low
    upper_shadow = last_high - max(last_open, last_close)

    breakout = detect_breakout(frame, lookback=20)
    recent_breakout_up = False
    recent_breakout_down = False
    for j in range(max(20, i - 5), i):
        if float(close.iloc[j]) > float(high.iloc[j - 20 : j].max()):
            recent_breakout_up = True
        if float(close.iloc[j]) < float(low.iloc[j - 20 : j].min()):
            recent_breakout_down = True

    long_reasons: list[str] = []
    short_reasons: list[str] = []

    if breakout.get("direction") == "up" and breakout.get("volume_confirmed"):
        long_reasons.append("20-bar breakout with volume expansion")
    if breakout.get("direction") == "down" and breakout.get("volume_confirmed"):
        short_reasons.append("20-bar breakdown with volume expansion")

    if recent_breakout_up and support is not None:
        if abs(last_low - support) <= 0.3 * atr_value and last_close >= support:
            long_reasons.append("Retest of broken resistance holding as support")
    if recent_breakout_down and resistance is not None:
        if abs(last_high - resistance) <= 0.3 * atr_value and last_close <= resistance:
            short_reasons.append("Retest of broken support holding as resistance")

    if support is not None and abs(last_low - support) <= 0.5 * atr_value:
        if last_close > last_open and lower_shadow >= body:
            long_reasons.append("Support rejection with a bullish close")
    if resistance is not None and abs(last_high - resistance) <= 0.5 * atr_value:
        if last_close < last_open and upper_shadow >= body:
            short_reasons.append("Resistance rejection with a bearish close")

    if _safe(ema20.iloc[i]) and _safe(ema50.iloc[i]):
        if (
            float(ema20.iloc[i]) > float(ema50.iloc[i])
            and rsi_value is not None
            and 40 <= rsi_value <= 60
            and abs(last_close - float(ema20.iloc[i])) <= 0.5 * atr_value
            and higher_lows
        ):
            long_reasons.append("Pullback to a rising EMA20 with higher lows")
        if (
            float(ema20.iloc[i]) < float(ema50.iloc[i])
            and rsi_value is not None
            and 40 <= rsi_value <= 60
            and abs(last_close - float(ema20.iloc[i])) <= 0.5 * atr_value
            and lower_highs
        ):
            short_reasons.append("Pullback to a falling EMA20 with lower highs")

    if _safe(ema20.iloc[i]) and _safe(ema50.iloc[i]) and _safe(sma50.iloc[i]):
        if (
            float(ema20.iloc[i]) > float(ema50.iloc[i]) > float(sma50.iloc[i])
            and last_close > float(ema20.iloc[i])
            and higher_lows
        ):
            long_reasons.append("Trend continuation: EMA20 > EMA50 > SMA50 with higher lows")
        if (
            float(ema20.iloc[i]) < float(ema50.iloc[i]) < float(sma50.iloc[i])
            and last_close < float(ema20.iloc[i])
            and lower_highs
        ):
            short_reasons.append("Trend continuation: EMA20 < EMA50 < SMA50 with lower highs")

    setups: list[dict[str, Any]] = []

    def build(direction: str, reasons: list[str]) -> dict[str, Any] | None:
        if not reasons:
            return None
        entry = last_close
        if direction == "long":
            stop = min(recent_low, entry - atr_multiplier * atr_value)
            risk = entry - stop
            target1 = entry + 1.5 * risk
            target2 = entry + 2.5 * risk
            zone = [entry * 0.9985, entry * 1.0015]
        else:
            stop = max(recent_high, entry + atr_multiplier * atr_value)
            risk = stop - entry
            target1 = entry - 1.5 * risk
            target2 = entry - 2.5 * risk
            zone = [entry * 0.9985, entry * 1.0015]
        if not np.isfinite(risk) or risk <= 0:
            return None
        rr = abs(target1 - entry) / risk
        if rr < min_rr:
            return None
        if direction == "long" and not (stop < entry < target1 < target2):
            return None
        if direction == "short" and not (stop > entry > target1 > target2):
            return None

        score = 45
        if volume_ratio is not None and volume_ratio >= 1.5:
            score += 15
        if momentum is not None and ((direction == "long" and momentum > 0) or (direction == "short" and momentum < 0)):
            score += 10
        if len(reasons) >= 2:
            score += 10
        if higher_timeframe_bias in {"bullish", "long"} and direction == "long":
            score += 15
        if higher_timeframe_bias in {"bearish", "short"} and direction == "short":
            score += 15
        score += min(5, int(round((breakout.get("volume_ratio") or 0) * 2)))
        score = max(0, min(100, score))

        expires = pd.Timestamp(frame["timestamp"].iloc[-1]) + pd.Timedelta(minutes=5 * expiry_bars)
        nearest_obstacle = resistance if direction == "long" else support
        return {
            "available": True,
            "setup_type": reasons[0],
            "direction": direction,
            "entry": round(entry, 4),
            "entry_zone": [round(zone[0], 4), round(zone[1], 4)],
            "stop_loss": round(stop, 4),
            "target_1": round(target1, 4),
            "target_2": round(target2, 4),
            "risk_per_share": round(risk, 4),
            "risk_reward": round(rr, 4),
            "reward_risk_ratio": round(rr, 4),
            "atr14": round(atr_value, 4),
            "volume_ratio": None if volume_ratio is None else round(volume_ratio, 4),
            "rsi14": None if rsi_value is None else round(rsi_value, 2),
            "momentum_confirmed": bool(
                momentum is not None
                and ((direction == "long" and momentum > 0) or (direction == "short" and momentum < 0))
            ),
            "higher_timeframe_bias": higher_timeframe_bias,
            "setup_quality": score,
            "setup_quality_label": "rule_based_not_probability",
            "reasons": reasons,
            "invalidation": (
                f"Close below {round(stop, 4)} or loss of the setup level for 2 bars"
                if direction == "long"
                else f"Close above {round(stop, 4)} or loss of the setup level for 2 bars"
            ),
            "expires_at": expires.isoformat(),
            "bar_status": bar_status,
            "nearest_obstacle": nearest_obstacle,
            "distance_to_obstacle_pct": pct_distance(entry, nearest_obstacle),
        }

    long_setup = build("long", long_reasons)
    short_setup = build("short", short_reasons)
    if long_setup:
        setups.append(long_setup)
    if short_setup:
        setups.append(short_setup)
    setups.sort(key=lambda item: (-int(item["setup_quality"]), item["direction"]))

    if not setups:
        return {
            "available": True,
            "setups": [],
            "best": None,
            "reason": "No valid 5m setup with acceptable risk/reward.",
            "higher_timeframe_bias": higher_timeframe_bias,
            "context": {
                "atr14": round(atr_value, 4),
                "volume_ratio": None if volume_ratio is None else round(volume_ratio, 4),
                "rsi14": None if rsi_value is None else round(rsi_value, 2),
                "support": support,
                "resistance": resistance,
                "breakout": breakout,
            },
        }

    return {
        "available": True,
        "setups": setups,
        "best": setups[0],
        "higher_timeframe_bias": higher_timeframe_bias,
        "context": {
            "atr14": round(atr_value, 4),
            "volume_ratio": None if volume_ratio is None else round(volume_ratio, 4),
            "rsi14": None if rsi_value is None else round(rsi_value, 2),
            "support": support,
            "resistance": resistance,
            "breakout": breakout,
        },
    }
