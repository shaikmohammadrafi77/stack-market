"""Market structure: swings, support/resistance, breakouts, springs/upthrusts."""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from app.services.analysis.indicators import atr, ema, sma, volume_sma
from app.services.analysis.timeframes import validate_ohlcv


def find_swings(df: pd.DataFrame, *, left: int = 2, right: int = 2) -> dict[str, list[dict[str, Any]]]:
    """Return confirmed pivot highs/lows (right bars must already be closed)."""
    frame = validate_ohlcv(df)
    highs: list[dict[str, Any]] = []
    lows: list[dict[str, Any]] = []
    if len(frame) < left + right + 1:
        return {"highs": highs, "lows": lows}

    high = frame["high"].to_numpy(dtype=float)
    low = frame["low"].to_numpy(dtype=float)
    timestamps = frame["timestamp"].to_numpy()

    for index in range(left, len(frame) - right):
        window_high = high[index - left : index + right + 1]
        window_low = low[index - left : index + right + 1]
        if high[index] >= window_high.max():
            highs.append(
                {
                    "index": index,
                    "timestamp": pd.Timestamp(timestamps[index]).isoformat(),
                    "price": round(float(high[index]), 4),
                }
            )
        if low[index] <= window_low.min():
            lows.append(
                {
                    "index": index,
                    "timestamp": pd.Timestamp(timestamps[index]).isoformat(),
                    "price": round(float(low[index]), 4),
                }
            )
    return {"highs": highs, "lows": lows}


def structure_state(df: pd.DataFrame) -> dict[str, Any]:
    frame = validate_ohlcv(df)
    swings = find_swings(frame)
    highs = swings["highs"]
    lows = swings["lows"]

    higher_highs = lower_highs = higher_lows = lower_lows = None
    if len(highs) >= 2:
        higher_highs = highs[-1]["price"] > highs[-2]["price"]
        lower_highs = highs[-1]["price"] < highs[-2]["price"]
    if len(lows) >= 2:
        higher_lows = lows[-1]["price"] > lows[-2]["price"]
        lower_lows = lows[-1]["price"] < lows[-2]["price"]

    if higher_highs and higher_lows:
        trend = "up"
        label = "Higher highs and higher lows"
    elif lower_highs and lower_lows:
        trend = "down"
        label = "Lower highs and lower lows"
    elif higher_highs and lower_lows:
        trend = "expanding"
        label = "Expanding range (higher highs, lower lows)"
    elif lower_highs and higher_lows:
        trend = "contracting"
        label = "Contracting range (lower highs, higher lows)"
    else:
        trend = "unknown"
        label = "Insufficient confirmed swings"

    return {
        "trend": trend,
        "label": label,
        "higher_highs": higher_highs,
        "higher_lows": higher_lows,
        "lower_highs": lower_highs,
        "lower_lows": lower_lows,
        "last_swing_high": highs[-1] if highs else None,
        "last_swing_low": lows[-1] if lows else None,
        "swing_high_count": len(highs),
        "swing_low_count": len(lows),
    }


def support_resistance(df: pd.DataFrame, *, max_levels: int = 6) -> dict[str, Any]:
    """Cluster recent pivot prices into support/resistance levels."""
    frame = validate_ohlcv(df)
    atr_now = float(atr(frame).dropna().iloc[-1]) if atr(frame).notna().any() else 0.0
    tolerance = max(atr_now * 0.5, float(frame["close"].iloc[-1]) * 0.002)
    swings = find_swings(frame, left=2, right=2)
    points = [(item["price"], "high", item["index"]) for item in swings["highs"]]
    points += [(item["price"], "low", item["index"]) for item in swings["lows"]]
    points.sort(key=lambda item: item[0])

    clusters: list[dict[str, Any]] = []
    for price, kind, index in points:
        if clusters and abs(price - clusters[-1]["price"]) <= tolerance:
            cluster = clusters[-1]
            cluster["price"] = (cluster["price"] * cluster["touches"] + price) / (
                cluster["touches"] + 1
            )
            cluster["touches"] += 1
            cluster["last_index"] = max(cluster["last_index"], index)
            cluster["kinds"].add(kind)
        else:
            clusters.append(
                {
                    "price": price,
                    "touches": 1,
                    "last_index": index,
                    "kinds": {kind},
                }
            )

    current = float(frame["close"].iloc[-1])
    levels: list[dict[str, Any]] = []
    for cluster in clusters:
        price = float(cluster["price"])
        distance_pct = ((price - current) / current) * 100.0 if current else None
        recency = len(frame) - int(cluster["last_index"])
        strength = int(cluster["touches"]) * 10 + max(0, 10 - min(10, recency // 5))
        levels.append(
            {
                "price": round(price, 4),
                "kind": "resistance" if price > current else "support",
                "touches": int(cluster["touches"]),
                "strength": strength,
                "distance_pct": None if distance_pct is None else round(distance_pct, 4),
                "pivot_types": sorted(cluster["kinds"]),
            }
        )

    levels.sort(key=lambda item: (-int(item["strength"]), abs(float(item["distance_pct"] or 0))))
    trimmed = levels[:max_levels]
    supports = sorted(
        [item["price"] for item in trimmed if item["kind"] == "support"], reverse=True
    )
    resistances = sorted([item["price"] for item in trimmed if item["kind"] == "resistance"])
    return {
        "levels": trimmed,
        "supports": supports,
        "resistances": resistances,
        "tolerance": round(tolerance, 4),
    }


def volume_trend(df: pd.DataFrame, *, window: int = 20) -> dict[str, Any]:
    frame = validate_ohlcv(df)
    average = volume_sma(frame["volume"], window)
    avg_last = float(average.dropna().iloc[-1]) if average.notna().any() else None
    last_volume = float(frame["volume"].iloc[-1])
    ratio = (last_volume / avg_last) if avg_last and avg_last > 0 else None
    recent = frame["volume"].tail(10).mean()
    prior = frame["volume"].tail(50).mean()
    direction = "flat"
    if prior and prior > 0:
        if recent > prior * 1.1:
            direction = "expanding"
        elif recent < prior * 0.9:
            direction = "contracting"
    return {
        "last_volume": last_volume,
        "average_volume": None if avg_last is None else round(avg_last, 4),
        "volume_ratio": None if ratio is None else round(float(ratio), 4),
        "trend": direction,
    }


def detect_breakout(df: pd.DataFrame, *, lookback: int = 20) -> dict[str, Any]:
    frame = validate_ohlcv(df)
    if len(frame) < lookback + 1:
        return {"status": "insufficient_data", "direction": None}
    prior_high = float(frame["high"].iloc[-lookback - 1 : -1].max())
    prior_low = float(frame["low"].iloc[-lookback - 1 : -1].min())
    close = float(frame["close"].iloc[-1])
    volumes = volume_sma(frame["volume"], lookback)
    avg_volume = float(volumes.dropna().iloc[-1]) if volumes.notna().any() else None
    volume_ratio = (
        float(frame["volume"].iloc[-1] / avg_volume) if avg_volume and avg_volume > 0 else None
    )

    direction = None
    if close > prior_high:
        direction = "up"
    elif close < prior_low:
        direction = "down"

    return {
        "status": "ok",
        "direction": direction,
        "close": close,
        "prior_high": round(prior_high, 4),
        "prior_low": round(prior_low, 4),
        "volume_ratio": None if volume_ratio is None else round(volume_ratio, 4),
        "volume_confirmed": bool(volume_ratio is not None and volume_ratio >= 1.5),
        "lookback": lookback,
    }


def detect_spring_upthrust(df: pd.DataFrame, *, lookback: int = 20) -> dict[str, Any]:
    """Wyckoff-style failed breaks over the last two completed bars."""
    frame = validate_ohlcv(df)
    if len(frame) < lookback + 3:
        return {"status": "insufficient_data"}
    prior_low = float(frame["low"].iloc[-lookback - 2 : -2].min())
    prior_high = float(frame["high"].iloc[-lookback - 2 : -2].max())
    last = frame.iloc[-1]
    previous = frame.iloc[-2]

    spring = bool(
        min(float(last["low"]), float(previous["low"])) < prior_low
        and float(last["close"]) > prior_low
    )
    upthrust = bool(
        max(float(last["high"]), float(previous["high"])) > prior_high
        and float(last["close"]) < prior_high
    )
    return {
        "status": "ok",
        "spring": spring,
        "upthrust": upthrust,
        "prior_support": round(prior_low, 4),
        "prior_resistance": round(prior_high, 4),
        "description": (
            "Failed breakdown below support (spring)."
            if spring
            else "Failed breakout above resistance (upthrust)."
            if upthrust
            else "No failed break detected."
        ),
    }


def quick_bias(df: pd.DataFrame) -> dict[str, Any]:
    """Lightweight directional bias used by dependency analysis."""
    frame = validate_ohlcv(df)
    close = frame["close"]
    ema20 = ema(close, 20).dropna()
    ema50 = ema(close, 50).dropna()
    sma50 = sma(close, 50).dropna()
    score = 0
    if len(ema20) and len(ema50):
        score += 1 if ema20.iloc[-1] > ema50.iloc[-1] else -1
    if len(sma50):
        score += 1 if close.iloc[-1] > sma50.iloc[-1] else -1
    structure = structure_state(frame)
    if structure["trend"] == "up":
        score += 1
    elif structure["trend"] == "down":
        score -= 1

    if score >= 2:
        label = "bullish"
    elif score <= -2:
        label = "bearish"
    else:
        label = "neutral"
    return {"label": label, "score": score, "structure": structure["trend"]}


def nearest_level(price: float, levels: list[float], *, side: str) -> float | None:
    if side == "support":
        candidates = [level for level in levels if level <= price]
        return max(candidates) if candidates else None
    candidates = [level for level in levels if level >= price]
    return min(candidates) if candidates else None


def distance_in_atr(price: float, level: float | None, atr_value: float | None) -> float | None:
    if level is None or atr_value is None or atr_value <= 0:
        return None
    value = abs(price - level) / atr_value
    return round(float(value), 4) if math.isfinite(value) else None


def pct_distance(price: float, level: float | None) -> float | None:
    if level is None or price <= 0:
        return None
    return round(((level - price) / price) * 100.0, 4)
