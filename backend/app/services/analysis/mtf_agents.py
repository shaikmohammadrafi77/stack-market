"""Multi-timeframe agents, classic chart patterns, trap evidence and confluence.

Three connected layers:

* ``higher_timeframe_agent`` - 1Y/1Mo/1W/1D structure, major S/R zones and
  classic chart patterns.
* ``intraday_agent`` - 15m/5m candle behaviour, VWAP, indicators, S/R
  reactions and possible market-trap evidence.
* ``execution_agent`` - 1m alerts that respect the decision engine and the
  risk manager. It never overrides a rejection.

Everything here is deterministic and rule based. Traps are labelled as
*possible* observable patterns; the code never claims to know participant
intent, and no accuracy or profit is promised.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Iterable

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr, ema, macd, rsi, sma, volume_sma
from app.services.analysis.harmonic_patterns import detect_harmonics
from app.services.analysis.smc import analyze_smc
from app.services.analysis.patterns import analyze_latest_candle, detect_patterns
from app.services.analysis.structure import (
    detect_breakout,
    find_swings,
    support_resistance,
    structure_state,
)
from app.services.analysis.timeframes import MARKET_TIMEZONE, validate_ohlcv

PatternHistoryLookup = Callable[[str, str, str], list[dict[str, Any]]]

BULLISH = "bullish"
BEARISH = "bearish"
NEUTRAL = "neutral"

FORMING = "FORMING"
CONFIRMED = "CONFIRMED"
FAILED = "FAILED"
INVALIDATED = "INVALIDATED"

TRAP_NOTE = (
    "Possible market-trap pattern based on observable OHLCV evidence only. "
    "Candle data cannot reveal the intentions of other participants."
)


# ---------------------------------------------------------------------------
# small numeric helpers
# ---------------------------------------------------------------------------
def _r(value: Any, digits: int = 4) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, digits) if math.isfinite(number) else None


def _ts(frame: pd.DataFrame, index: int) -> str:
    return pd.Timestamp(frame.iloc[index]["timestamp"]).isoformat()


def _atr_now(frame: pd.DataFrame) -> float:
    series = atr(frame).dropna()
    if len(series):
        value = float(series.iloc[-1])
        if math.isfinite(value) and value > 0:
            return value
    return max(float(frame["close"].iloc[-1]) * 0.01, 1e-9)


def _volume_ratio(frame: pd.DataFrame, window: int = 20) -> float | None:
    average = volume_sma(frame["volume"], window).dropna()
    if not len(average) or float(average.iloc[-1]) <= 0:
        return None
    return round(float(frame["volume"].iloc[-1]) / float(average.iloc[-1]), 4)


def _session_vwap(frame: pd.DataFrame) -> float | None:
    """Session-anchored VWAP (IST trading day), never interpolated."""
    if frame is None or frame.empty or "volume" not in frame:
        return None
    frame = validate_ohlcv(frame)
    typical = (frame["high"] + frame["low"] + frame["close"]) / 3.0
    day = frame["timestamp"].dt.tz_convert(MARKET_TIMEZONE).dt.date
    pv = (typical * frame["volume"]).groupby(day).cumsum()
    volume = frame["volume"].groupby(day).cumsum().replace(0.0, np.nan)
    vwap = (pv / volume).replace([np.inf, -np.inf], np.nan).dropna()
    return _r(vwap.iloc[-1]) if len(vwap) else None


def _trend_slope(values: Iterable[float]) -> float:
    series = np.asarray([float(value) for value in values], dtype=float)
    if len(series) < 2 or not np.isfinite(series).all():
        return 0.0
    x = np.arange(len(series), dtype=float)
    x_centered = x - x.mean()
    denominator = float((x_centered**2).sum())
    if denominator <= 0:
        return 0.0
    return float((x_centered * (series - series.mean())).sum() / denominator)


# ---------------------------------------------------------------------------
# classic chart patterns
# ---------------------------------------------------------------------------
def _status(
    frame: pd.DataFrame,
    *,
    direction: str,
    confirmation: float,
    invalidation: float,
    formed_at: int,
) -> tuple[str, bool, bool]:
    """Return (status, confirmation_seen, invalidation_seen).

    A pattern is CONFIRMED only when the latest completed close is beyond the
    confirmation level. An incomplete pattern is never reported as confirmed.
    """
    after = frame.iloc[formed_at:]
    if after.empty:
        return FORMING, False, False
    close = after["close"].astype(float)
    if direction == BEARISH:
        confirm_seen = bool((close > confirmation).any()) if False else bool(
            (close < confirmation).any()
        )
        invalid_seen = bool((close > invalidation).any())
        last_beyond = float(close.iloc[-1]) < confirmation
    else:
        confirm_seen = bool((close > confirmation).any())
        invalid_seen = bool((close < invalidation).any())
        last_beyond = float(close.iloc[-1]) > confirmation

    if confirm_seen and last_beyond:
        return CONFIRMED, True, invalid_seen
    if confirm_seen and not last_beyond:
        return FAILED, True, invalid_seen
    if invalid_seen:
        return INVALIDATED, False, True
    return FORMING, False, False


def _pattern_record(
    frame: pd.DataFrame,
    *,
    name: str,
    direction: str,
    category: str,
    start_index: int,
    end_index: int,
    upper: float,
    lower: float,
    confirmation: float,
    invalidation: float,
    evidence: list[str],
    bias_note: str | None = None,
    breakout_volume_ratio: float | None = None,
    history_lookup: PatternHistoryLookup | None = None,
    timeframe: str = "1D",
) -> dict[str, Any]:
    status, confirm_seen, invalid_seen = _status(
        frame,
        direction=direction,
        confirmation=confirmation,
        invalidation=invalidation,
        formed_at=end_index,
    )
    average = volume_sma(frame["volume"], 20)
    formation_volume = frame["volume"].iloc[start_index : end_index + 1]
    baseline = average.iloc[max(0, start_index - 1)] if len(average) else np.nan
    formation_ratio = None
    if np.isfinite(baseline) and float(baseline) > 0:
        formation_ratio = _r(float(formation_volume.mean()) / float(baseline), 4)
    volume_confirmed = bool(
        (breakout_volume_ratio is not None and breakout_volume_ratio >= 1.5)
        or (formation_ratio is not None and formation_ratio >= 1.2)
    )

    examples: list[dict[str, Any]] = []
    if history_lookup is not None:
        try:
            examples = history_lookup(name, direction, timeframe)[:5]
        except Exception:  # noqa: BLE001 - history is optional evidence
            examples = []

    return {
        "name": name,
        "direction": direction,
        "category": category,
        "formation_start": _ts(frame, start_index),
        "formation_end": _ts(frame, end_index),
        "formation_start_index": int(start_index),
        "formation_end_index": int(end_index),
        "price_boundaries": {"upper": _r(upper), "lower": _r(lower)},
        "confirmation_level": _r(confirmation),
        "invalidation_level": _r(invalidation),
        "volume": {
            "average_ratio": formation_ratio,
            "breakout_ratio": breakout_volume_ratio,
            "confirmed": volume_confirmed,
            "note": (
                "Volume expansion supports the pattern; absence of volume weakens it."
                if volume_confirmed
                else "Volume did not clearly expand; treat the pattern as weaker evidence."
            ),
        },
        "historical_examples": examples,
        "status": status,
        "confirmation_seen": confirm_seen,
        "invalidation_seen": invalid_seen,
        "evidence": evidence,
        "bias_note": bias_note,
        "explanation": {
            "formation": f"{name} geometry detected between the recorded pivots.",
            "confirmation": (
                f"A close beyond {_r(confirmation)} is required for confirmation."
            ),
            "invalidation": (
                f"A close beyond {_r(invalidation)} invalidates the pattern."
            ),
        },
    }


def detect_classic_patterns(
    df: pd.DataFrame,
    *,
    timeframe: str = "1D",
    history_lookup: PatternHistoryLookup | None = None,
    max_patterns: int = 14,
) -> list[dict[str, Any]]:
    """Detect classic chart patterns from confirmed swing pivots.

    Patterns are evidence, not signals. Every record carries explicit
    boundaries, confirmation/invalidation levels and a FORMING / CONFIRMED /
    FAILED / INVALIDATED status.
    """
    if df is None or len(df) < 12:
        return []
    frame = validate_ohlcv(df).reset_index(drop=True)
    swings = find_swings(frame, left=2, right=2)
    highs = swings["highs"]
    lows = swings["lows"]
    if len(highs) < 2 or len(lows) < 2:
        return []

    atr_value = _atr_now(frame)
    last_close = float(frame["close"].iloc[-1])
    tolerance = max(atr_value * 0.75, last_close * 0.01)
    results: list[dict[str, Any]] = []

    def add(record: dict[str, Any] | None) -> None:
        if record is not None:
            results.append(record)

    def h(index: int) -> dict[str, Any]:
        return highs[index]

    def l(index: int) -> dict[str, Any]:
        return lows[index]

    # --- head & shoulders / inverse -------------------------------------
    if len(highs) >= 3:
        h1, h2, h3 = highs[-3], highs[-2], highs[-1]
        shoulder_tol = max(tolerance, h2["price"] * 0.01)
        if h2["price"] > h1["price"] and h2["price"] > h3["price"]:
            if abs(h1["price"] - h3["price"]) <= shoulder_tol:
                between = [low for low in lows if h1["index"] < low["index"] < h3["index"]]
                if between:
                    neckline = float(np.mean([item["price"] for item in between[-2:]]))
                    add(
                        _pattern_record(
                            frame,
                            name="Head and Shoulders",
                            direction=BEARISH,
                            category="reversal",
                            start_index=int(h1["index"]),
                            end_index=int(h3["index"]),
                            upper=float(h2["price"]),
                            lower=neckline,
                            confirmation=neckline,
                            invalidation=float(h2["price"]) + tolerance * 0.25,
                            evidence=[
                                f"Three swing highs with the middle highest ({h2['price']}).",
                                "Shoulders are within tolerance of each other.",
                                f"Neckline from intervening lows: {round(neckline, 4)}.",
                            ],
                            breakout_volume_ratio=_volume_ratio(frame),
                            history_lookup=history_lookup,
                            timeframe=timeframe,
                        )
                    )
    if len(lows) >= 3:
        l1, l2, l3 = lows[-3], lows[-2], lows[-1]
        shoulder_tol = max(tolerance, l2["price"] * 0.01)
        if l2["price"] < l1["price"] and l2["price"] < l3["price"]:
            if abs(l1["price"] - l3["price"]) <= shoulder_tol:
                between = [high for high in highs if l1["index"] < high["index"] < l3["index"]]
                if between:
                    neckline = float(np.mean([item["price"] for item in between[-2:]]))
                    add(
                        _pattern_record(
                            frame,
                            name="Inverse Head and Shoulders",
                            direction=BULLISH,
                            category="reversal",
                            start_index=int(l1["index"]),
                            end_index=int(l3["index"]),
                            upper=neckline,
                            lower=float(l2["price"]),
                            confirmation=neckline,
                            invalidation=float(l2["price"]) - tolerance * 0.25,
                            evidence=[
                                f"Three swing lows with the middle lowest ({l2['price']}).",
                                "Shoulders are within tolerance of each other.",
                                f"Neckline from intervening highs: {round(neckline, 4)}.",
                            ],
                            breakout_volume_ratio=_volume_ratio(frame),
                            history_lookup=history_lookup,
                            timeframe=timeframe,
                        )
                    )

    # --- double top / bottom --------------------------------------------
    if len(highs) >= 2:
        h1, h2 = highs[-2], highs[-1]
        if abs(h1["price"] - h2["price"]) <= tolerance:
            between = [
                low
                for low in lows
                if h1["index"] < low["index"] < h2["index"]
            ]
            if between:
                neckline = float(min(item["price"] for item in between))
                add(
                    _pattern_record(
                        frame,
                        name="Double Top",
                        direction=BEARISH,
                        category="reversal",
                        start_index=int(h1["index"]),
                        end_index=int(h2["index"]),
                        upper=max(h1["price"], h2["price"]),
                        lower=neckline,
                        confirmation=neckline,
                        invalidation=max(h1["price"], h2["price"]) + tolerance * 0.25,
                        evidence=[
                            "Two swing highs within one ATR-based tolerance.",
                            f"Intervening low (neckline): {round(neckline, 4)}.",
                        ],
                        breakout_volume_ratio=_volume_ratio(frame),
                        history_lookup=history_lookup,
                        timeframe=timeframe,
                    )
                )
    if len(lows) >= 2:
        l1, l2 = lows[-2], lows[-1]
        if abs(l1["price"] - l2["price"]) <= tolerance:
            between = [
                high
                for high in highs
                if l1["index"] < high["index"] < l2["index"]
            ]
            if between:
                neckline = float(max(item["price"] for item in between))
                add(
                    _pattern_record(
                        frame,
                        name="Double Bottom",
                        direction=BULLISH,
                        category="reversal",
                        start_index=int(l1["index"]),
                        end_index=int(l2["index"]),
                        upper=neckline,
                        lower=min(l1["price"], l2["price"]),
                        confirmation=neckline,
                        invalidation=min(l1["price"], l2["price"]) - tolerance * 0.25,
                        evidence=[
                            "Two swing lows within one ATR-based tolerance.",
                            f"Intervening high (neckline): {round(neckline, 4)}.",
                        ],
                        breakout_volume_ratio=_volume_ratio(frame),
                        history_lookup=history_lookup,
                        timeframe=timeframe,
                    )
                )

    # --- triangles and wedges ------------------------------------------
    if len(highs) >= 3 and len(lows) >= 3:
        hh = [highs[-3], highs[-2], highs[-1]]
        ll = [lows[-3], lows[-2], lows[-1]]
        high_slope = _trend_slope([item["price"] for item in hh])
        low_slope = _trend_slope([item["price"] for item in ll])
        high_range = max(item["price"] for item in hh) - min(item["price"] for item in hh)
        low_range = max(item["price"] for item in ll) - min(item["price"] for item in ll)
        upper = float(np.mean([item["price"] for item in hh[-2:]]))
        lower = float(np.mean([item["price"] for item in ll[-2:]]))
        start_index = int(min(hh[0]["index"], ll[0]["index"]))
        end_index = int(max(hh[-1]["index"], ll[-1]["index"]))

        def triangle(
            name: str,
            direction: str,
            *,
            note: str | None = None,
            category: str = "continuation",
        ) -> None:
            add(
                _pattern_record(
                    frame,
                    name=name,
                    direction=direction,
                    category=category,
                    start_index=start_index,
                    end_index=end_index,
                    upper=upper,
                    lower=lower,
                    confirmation=upper if direction == BULLISH else lower,
                    invalidation=lower if direction == BULLISH else upper,
                    evidence=[
                        f"Last three swing highs: {[round(item['price'], 4) for item in hh]}.",
                        f"Last three swing lows: {[round(item['price'], 4) for item in ll]}.",
                        f"High slope {round(high_slope, 4)}; low slope {round(low_slope, 4)}.",
                    ],
                    bias_note=note,
                    breakout_volume_ratio=_volume_ratio(frame),
                    history_lookup=history_lookup,
                    timeframe=timeframe,
                )
            )

        if high_range <= tolerance and low_slope > 0:
            triangle(
                "Ascending Triangle",
                BULLISH,
                note="Flat resistance with rising lows; breakout direction is not guaranteed.",
            )
        elif low_range <= tolerance and high_slope < 0:
            triangle(
                "Descending Triangle",
                BEARISH,
                note="Flat support with falling highs; breakdown direction is not guaranteed.",
            )
        elif high_slope < 0 and low_slope > 0:
            triangle(
                "Symmetrical Triangle",
                NEUTRAL,
                note="Converging boundaries; direction is unresolved until a close breaks out.",
            )
        elif high_slope > 0 and low_slope > 0 and high_slope < low_slope:
            triangle(
                "Rising Wedge",
                BEARISH,
                note="Both boundaries rise but converge; a bearish bias is a convention, not a guarantee.",
                category="reversal",
            )
        elif high_slope < 0 and low_slope < 0 and high_slope > low_slope:
            triangle(
                "Falling Wedge",
                BULLISH,
                note="Both boundaries fall but converge; a bullish bias is a convention, not a guarantee.",
                category="reversal",
            )

    # --- flags and pennants --------------------------------------------
    lookback = min(60, len(frame) - 2)
    if lookback >= 15:
        window = frame.iloc[-lookback:]
        pole_bars = max(4, lookback // 6)
        pole = window.iloc[:pole_bars]
        consolidation = window.iloc[pole_bars:]
        pole_move = float(pole["close"].iloc[-1]) - float(pole["close"].iloc[0])
        cons_range = float(consolidation["high"].max() - consolidation["low"].min())
        if abs(pole_move) >= 2 * atr_value and len(consolidation) >= 3:
            if cons_range <= abs(pole_move) * 0.6:
                cons_highs = consolidation["high"].to_numpy(dtype=float)
                cons_lows = consolidation["low"].to_numpy(dtype=float)
                converging = _trend_slope(cons_highs) < 0 and _trend_slope(cons_lows) > 0
                direction = BULLISH if pole_move > 0 else BEARISH
                name = (
                    "Bullish Pennant" if direction == BULLISH else "Bearish Pennant"
                ) if converging else (
                    "Bullish Flag" if direction == BULLISH else "Bearish Flag"
                )
                upper = float(consolidation["high"].max())
                lower = float(consolidation["low"].min())
                confirmation = upper if direction == BULLISH else lower
                invalidation = lower if direction == BULLISH else upper
                add(
                    _pattern_record(
                        frame,
                        name=name,
                        direction=direction,
                        category="continuation",
                        start_index=int(window.index[0]),
                        end_index=int(window.index[-1]),
                        upper=upper,
                        lower=lower,
                        confirmation=confirmation,
                        invalidation=invalidation,
                        evidence=[
                            f"Impulse leg of {round(abs(pole_move), 4)} (>= 2x ATR).",
                            f"Consolidation range {round(cons_range, 4)} is small versus the pole.",
                            "Consolidation volume is compared with the 20-bar average.",
                        ],
                        breakout_volume_ratio=_volume_ratio(frame),
                        history_lookup=history_lookup,
                        timeframe=timeframe,
                    )
                )

    # --- cup and handle --------------------------------------------------
    if len(frame) >= 40:
        cup_window = min(120, len(frame))
        cup = frame.iloc[-cup_window:]
        segment = max(10, len(cup) // 4)
        left_rim = cup.iloc[:segment]["high"].max()
        right_rim = cup.iloc[-segment - 5 : -5]["high"].max() if len(cup) > segment + 10 else None
        bottom_slice = cup.iloc[segment : len(cup) - segment]
        if right_rim is not None and len(bottom_slice) >= 10:
            bottom = float(bottom_slice["low"].min())
            rim = float((float(left_rim) + float(right_rim)) / 2.0)
            depth = rim - bottom
            handle = cup.iloc[-5:]
            handle_low = float(handle["low"].min())
            if depth > tolerance * 2 and abs(float(left_rim) - float(right_rim)) <= max(tolerance, rim * 0.02):
                if handle_low > bottom + depth * 0.4 and handle_low < rim:
                    add(
                        _pattern_record(
                            frame,
                            name="Cup and Handle",
                            direction=BULLISH,
                            category="continuation",
                            start_index=int(cup.index[0]),
                            end_index=int(cup.index[-1]),
                            upper=rim,
                            lower=bottom,
                            confirmation=rim,
                            invalidation=handle_low,
                            evidence=[
                                f"Rounded base with depth {round(depth, 4)}.",
                                "Rims are within tolerance of each other.",
                                "Handle pullback stays in the upper half of the cup.",
                            ],
                            breakout_volume_ratio=_volume_ratio(frame),
                            history_lookup=history_lookup,
                            timeframe=timeframe,
                        )
                    )

    # one record per (name, formation end) and newest first
    deduped: dict[tuple[str, str], dict[str, Any]] = {}
    for record in results:
        deduped[(record["name"], record["formation_end"])] = record
    ordered = sorted(
        deduped.values(),
        key=lambda item: item["formation_end_index"],
        reverse=True,
    )
    return ordered[:max_patterns]


# ---------------------------------------------------------------------------
# Layer 1: higher-timeframe structure agent
# ---------------------------------------------------------------------------
HTF_KEYS = ("1Y", "1MO", "1W", "1D")
HTF_WEIGHT = {"1Y": 4, "1MO": 3, "1W": 2, "1D": 1}


def higher_timeframe_agent(
    frames: dict[str, pd.DataFrame],
    *,
    history_lookup: PatternHistoryLookup | None = None,
) -> dict[str, Any]:
    timeframes: dict[str, Any] = {}
    zone_points: list[tuple[float, int, str]] = []
    structure_scores: list[tuple[str, int]] = []
    all_patterns: list[dict[str, Any]] = []

    for key in HTF_KEYS:
        frame = frames.get(key)
        entry: dict[str, Any] = {
            "key": key,
            "rows": 0 if frame is None else int(len(frame)),
            "status": "missing",
        }
        if frame is None or len(frame) < 5:
            entry["reason"] = "insufficient_data"
            timeframes[key] = entry
            continue
        frame = validate_ohlcv(frame)
        structure = structure_state(frame)
        levels = support_resistance(frame, max_levels=8)
        classic = detect_classic_patterns(
            frame,
            timeframe=key,
            history_lookup=history_lookup,
        )
        harmonics = detect_harmonics(
            frame, timeframe=key, history_lookup=history_lookup
        )
        breakout = detect_breakout(frame, lookback=min(20, max(3, len(frame) - 1)))
        entry.update(
            {
                "status": "ok",
                "close": _r(frame["close"].iloc[-1], 2),
                "structure": structure,
                "levels": levels["levels"],
                "patterns": classic,
                "harmonic_patterns": harmonics,
                "breakout": breakout,
                "pattern_count": len(classic),
                "smc": analyze_smc(frame, timeframe=key),
            }
        )
        timeframes[key] = entry
        for level in levels["levels"]:
            zone_points.append((float(level["price"]), HTF_WEIGHT[key], key))
        trend = structure.get("trend")
        if trend == "up":
            structure_scores.append((key, HTF_WEIGHT[key]))
        elif trend == "down":
            structure_scores.append((key, -HTF_WEIGHT[key]))
        all_patterns.extend(classic)

    score = sum(weight for _, weight in structure_scores)
    if score >= 3:
        bias = BULLISH
    elif score <= -3:
        bias = BEARISH
    else:
        bias = NEUTRAL

    # cluster multi-timeframe zones
    zones: list[dict[str, Any]] = []
    for price, weight, key in sorted(zone_points):
        tolerance = max(price * 0.004, 1e-9)
        if zones and abs(price - zones[-1]["price"]) <= tolerance:
            zone = zones[-1]
            zone["price"] = (zone["price"] * zone["weight"] + price * weight) / (
                zone["weight"] + weight
            )
            zone["weight"] += weight
            zone["timeframes"].add(key)
        else:
            zones.append(
                {
                    "price": price,
                    "weight": weight,
                    "timeframes": {key},
                }
            )
    current = None
    for key in ("1D", "1H", "5M"):
        frame = frames.get(key)
        if frame is not None and len(frame):
            current = float(frame["close"].iloc[-1])
            break
    zone_list = []
    for zone in zones:
        price = float(zone["price"])
        zone_list.append(
            {
                "price": _r(price, 2),
                "strength": int(zone["weight"] * len(zone["timeframes"])),
                "timeframes": sorted(zone["timeframes"]),
                "kind": (
                    "resistance"
                    if current is not None and price > current
                    else "support"
                ),
                "distance_pct": (
                    None
                    if current is None or current <= 0
                    else _r(((price - current) / current) * 100.0, 2)
                ),
            }
        )
    zone_list.sort(key=lambda item: (-int(item["strength"]), abs(float(item["distance_pct"] or 0))))

    return {
        "agent": "higher_timeframe_structure",
        "status": "ok" if any(entry["status"] == "ok" for entry in timeframes.values()) else "unavailable",
        "bias": bias,
        "weighted_score": score,
        "timeframes": timeframes,
        "major_zones": zone_list[:10],
        "patterns": all_patterns,
        "pattern_status_counts": {
            status: sum(1 for item in all_patterns if item["status"] == status)
            for status in (FORMING, CONFIRMED, FAILED, INVALIDATED)
        },
        "notes": [
            "1Y candles are few even with ten years of daily history; insufficient history is reported, not filled.",
            "Pattern status is geometry plus close-based confirmation, never a probability.",
        ],
    }


# ---------------------------------------------------------------------------
# Layer 2: intraday candle behaviour + trap evidence
# ---------------------------------------------------------------------------
def detect_traps(df: pd.DataFrame, *, lookback: int = 20) -> list[dict[str, Any]]:
    """Possible bull/bear traps, sweeps, failed retests and low-volume breaks.

    These are observable patterns, not claims about who caused them.
    """
    if df is None or len(df) < lookback + 4:
        return []
    frame = validate_ohlcv(df).reset_index(drop=True)
    atr_value = _atr_now(frame)
    vol_avg = volume_sma(frame["volume"], 20).to_numpy(dtype=float)
    traps: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()

    def volume_ratio(index: int) -> float | None:
        average = vol_avg[index]
        if not np.isfinite(average) or average <= 0:
            return None
        return _r(float(frame["volume"].iloc[index]) / float(average), 4)

    for index in range(max(lookback, len(frame) - 6), len(frame)):
        prior = frame.iloc[index - lookback : index]
        prior_high = float(prior["high"].max())
        prior_low = float(prior["low"].min())
        bar = frame.iloc[index]
        ratio = volume_ratio(index)
        later = frame.iloc[index + 1 :]
        reversal_down = bool(len(later) and (later["close"] < prior_high).any())
        reversal_up = bool(len(later) and (later["close"] > prior_low).any())

        def add(trap_type: str, level: float, evidence: list[str], reversal: bool) -> None:
            key = (index, trap_type)
            if key in seen:
                return
            seen.add(key)
            traps.append(
                {
                    "trap_type": trap_type,
                    "label": f"Possible {trap_type.replace('_', ' ')}",
                    "bar_index": int(index),
                    "timestamp": _ts(frame, index),
                    "price_level": _r(level, 2),
                    "what_happened": evidence[0],
                    "evidence": evidence,
                    "volume_ratio": ratio,
                    "volume_sufficient": bool(ratio is not None and ratio >= 1.2),
                    "reversal_confirmed": bool(reversal),
                    "invalidation": (
                        "A sustained close back beyond the swept level would weaken "
                        "the trap interpretation."
                    ),
                    "is_inference": True,
                    "intent_note": TRAP_NOTE,
                }
            )

        if float(bar["high"]) > prior_high and float(bar["close"]) < prior_high:
            add(
                "bull_trap",
                prior_high,
                [
                    f"High {round(float(bar['high']), 4)} traded above the {lookback}-bar high "
                    f"{round(prior_high, 4)} but the bar closed back below it.",
                    "This is the shape of a failed upside breakout / liquidity sweep.",
                ],
                reversal_down,
            )
        if float(bar["low"]) < prior_low and float(bar["close"]) > prior_low:
            add(
                "bear_trap",
                prior_low,
                [
                    f"Low {round(float(bar['low']), 4)} traded below the {lookback}-bar low "
                    f"{round(prior_low, 4)} but the bar closed back above it.",
                    "This is the shape of a failed downside breakout / liquidity sweep.",
                ],
                reversal_up,
            )
        if float(bar["close"]) > prior_high and ratio is not None and ratio < 1.0:
            add(
                "low_volume_breakout",
                prior_high,
                [
                    f"Close {round(float(bar['close']), 4)} is above the prior high "
                    f"{round(prior_high, 4)} on {ratio:.2f}x average volume.",
                    "Breakouts without volume expansion are weaker evidence.",
                ],
                False,
            )
        if float(bar["close"]) < prior_low and ratio is not None and ratio < 1.0:
            add(
                "low_volume_breakdown",
                prior_low,
                [
                    f"Close {round(float(bar['close']), 4)} is below the prior low "
                    f"{round(prior_low, 4)} on {ratio:.2f}x average volume.",
                    "Breakdowns without volume expansion are weaker evidence.",
                ],
                False,
            )
        if index >= 2:
            prior_bar = frame.iloc[index - 1]
            if (
                float(prior_bar["close"]) > prior_high
                and float(bar["close"]) < prior_high
                and float(bar["high"]) >= float(prior_bar["high"])
            ):
                add(
                    "failed_retest",
                    prior_high,
                    [
                        "The previous bar closed above resistance and this bar failed the retest.",
                        f"Resistance involved: {round(prior_high, 4)}.",
                    ],
                    True,
                )
            if (
                float(prior_bar["close"]) < prior_low
                and float(bar["close"]) > prior_low
                and float(bar["low"]) <= float(prior_bar["low"])
            ):
                add(
                    "failed_retest",
                    prior_low,
                    [
                        "The previous bar closed below support and this bar failed the retest.",
                        f"Support involved: {round(prior_low, 4)}.",
                    ],
                    True,
                )

    # keep the newest, most informative entries
    traps.sort(key=lambda item: (-item["bar_index"], item["trap_type"]))
    return traps[:8]


def intraday_agent(
    frames: dict[str, pd.DataFrame],
    *,
    history_lookup: PatternHistoryLookup | None = None,
) -> dict[str, Any]:
    timeframes: dict[str, Any] = {}
    traps: list[dict[str, Any]] = []
    biases: list[str] = []

    for key in ("15M", "5M"):
        frame = frames.get(key)
        if frame is None or len(frame) < 30:
            timeframes[key] = {
                "key": key,
                "status": "insufficient_data",
                "rows": 0 if frame is None else int(len(frame)),
            }
            continue
        frame = validate_ohlcv(frame)
        levels = support_resistance(frame, max_levels=8)
        pattern_list = detect_patterns(
            frame,
            support_levels=levels["supports"],
            resistance_levels=levels["resistances"],
            provisional_last=False,
        )
        latest = analyze_latest_candle(
            frame,
            support_levels=levels["supports"],
            resistance_levels=levels["resistances"],
        )
        classic = detect_classic_patterns(
            frame,
            timeframe=key,
            history_lookup=history_lookup,
        )
        harmonics = detect_harmonics(
            frame, timeframe=key, history_lookup=history_lookup
        )
        trap_list = detect_traps(frame)
        traps.extend(trap_list)
        vwap = _session_vwap(frame)
        close = float(frame["close"].iloc[-1])
        ema20 = ema(frame["close"], 20).dropna()
        ema50 = ema(frame["close"], 50).dropna()
        rsi14 = rsi(frame["close"], 14).dropna()
        macd_hist = macd(frame["close"])["histogram"].dropna()
        structure = structure_state(frame)
        if structure["trend"] == "up":
            biases.append(BULLISH)
        elif structure["trend"] == "down":
            biases.append(BEARISH)
        timeframes[key] = {
            "key": key,
            "status": "ok",
            "rows": int(len(frame)),
            "close": _r(close, 2),
            "structure": structure,
            "levels": levels["levels"],
            "vwap": vwap,
            "price_vs_vwap": (
                None if vwap is None else ("above" if close > vwap else "below")
            ),
            "indicators": {
                "ema20": _r(ema20.iloc[-1]) if len(ema20) else None,
                "ema50": _r(ema50.iloc[-1]) if len(ema50) else None,
                "rsi14": _r(rsi14.iloc[-1], 2) if len(rsi14) else None,
                "macd_histogram": _r(macd_hist.iloc[-1]) if len(macd_hist) else None,
                "atr14": _r(_atr_now(frame)),
                "volume_ratio": _volume_ratio(frame),
            },
            "latest_candle": latest,
            "candle_patterns": pattern_list[-10:],
            "classic_patterns": classic,
            "harmonic_patterns": harmonics,
            "possible_traps": trap_list,
            "smc": analyze_smc(frame, timeframe=key),
            "volume_trend": (
                "expanding"
                if (_volume_ratio(frame) or 0) >= 1.2
                else "contracting"
                if (_volume_ratio(frame) or 1) < 0.8
                else "average"
            ),
        }

    if biases.count(BULLISH) == len(biases) and biases:
        bias = BULLISH
    elif biases.count(BEARISH) == len(biases) and biases:
        bias = BEARISH
    elif biases:
        bias = "mixed"
    else:
        bias = NEUTRAL

    return {
        "agent": "intraday_candle_behaviour",
        "status": "ok" if any(entry["status"] == "ok" for entry in timeframes.values()) else "unavailable",
        "bias": bias,
        "timeframes": timeframes,
        "possible_traps": traps[:12],
        "trap_note": TRAP_NOTE,
        "notes": [
            "Traps are possible patterns derived from OHLCV; participant intent is not observable.",
            "VWAP is session-anchored in IST and is never interpolated.",
        ],
    }


# ---------------------------------------------------------------------------
# Layer 3: one-minute live alert agent
# ---------------------------------------------------------------------------
def _risk_defaults() -> dict[str, float]:
    return {
        "capital": 100_000.0,
        "risk_per_trade_pct": 1.0,
        "min_risk_reward": 1.5,
    }


def _position_size(
    *, entry: float | None, stop: float | None, risk: dict[str, float]
) -> dict[str, Any]:
    if entry is None or stop is None or entry <= 0 or stop <= 0:
        return {
            "available": False,
            "reason": "Entry and stop are required for position sizing.",
        }
    per_share = abs(entry - stop)
    if per_share <= 0:
        return {"available": False, "reason": "Stop equals entry; risk per share is zero."}
    risk_amount = float(risk["capital"]) * float(risk["risk_per_trade_pct"]) / 100.0
    quantity = int(math.floor(risk_amount / per_share))
    return {
        "available": quantity > 0,
        "capital": _r(risk["capital"], 2),
        "risk_per_trade_pct": _r(risk["risk_per_trade_pct"], 2),
        "risk_amount": _r(risk_amount, 2),
        "risk_per_share": _r(per_share, 2),
        "quantity": quantity,
        "estimated_max_loss": _r(quantity * per_share, 2),
        "formula": "floor(capital * risk% / |entry - stop|)",
        "note": "Simulation sizing only; broker margin, slippage and lot size are not modelled.",
    }


def _execution_bias(frame: pd.DataFrame | None) -> dict[str, Any]:
    if frame is None or len(frame) < 15:
        return {"status": "insufficient_data", "bias": None, "detail": "Not enough 1m bars."}
    close = frame["close"]
    ema9 = ema(close, 9).dropna()
    ema21 = ema(close, 21).dropna()
    hist = macd(close)["histogram"].dropna()
    rsi14 = rsi(close, 14).dropna()
    score = 0
    reasons: list[str] = []
    if len(ema9) and len(ema21):
        if float(ema9.iloc[-1]) > float(ema21.iloc[-1]):
            score += 1
            reasons.append("EMA9 above EMA21")
        else:
            score -= 1
            reasons.append("EMA9 below EMA21")
    if len(hist):
        if float(hist.iloc[-1]) > 0:
            score += 1
            reasons.append("MACD histogram positive")
        else:
            score -= 1
            reasons.append("MACD histogram negative")
    if len(rsi14):
        if float(rsi14.iloc[-1]) >= 55:
            score += 1
            reasons.append("RSI >= 55")
        elif float(rsi14.iloc[-1]) <= 45:
            score -= 1
            reasons.append("RSI <= 45")
    bias = BULLISH if score >= 2 else BEARISH if score <= -2 else NEUTRAL
    return {
        "status": "ok",
        "bias": bias,
        "score": score,
        "reasons": reasons,
        "last_close": _r(close.iloc[-1], 2),
        "rows": int(len(frame)),
    }


def execution_agent(
    frame: pd.DataFrame | None,
    *,
    ticker: str,
    decision: dict[str, Any],
    htf: dict[str, Any],
    intraday: dict[str, Any],
    source_meta: dict[str, Any] | None = None,
    risk: dict[str, float] | None = None,
    exchange: str = "NSE",
) -> dict[str, Any]:
    """Event-driven 1m alerts that can never override a higher-level rejection."""
    risk = risk or _risk_defaults()
    source = (source_meta or {}).get("provider") or (source_meta or {}).get("daily") or "configured market-data provider"
    timestamp = (
        pd.Timestamp(frame["timestamp"].iloc[-1]).isoformat()
        if frame is not None and len(frame)
        else None
    )
    price = None
    if frame is not None and len(frame):
        price = float(frame["close"].iloc[-1])
    execution = _execution_bias(frame)
    levels = decision.get("levels") or {}
    entry = levels.get("entry")
    stop = levels.get("stop_loss")
    target1 = levels.get("target_1")
    target2 = levels.get("target_2")
    direction = decision.get("direction")
    decision_value = decision.get("decision")
    rr = levels.get("risk_reward")
    sizing = _position_size(entry=entry, stop=stop, risk=risk)

    htf_evidence = [
        f"Higher-timeframe bias: {htf.get('bias')} (weighted score {htf.get('weighted_score')}).",
        *[
            f"{key}: structure {((entry or {}).get('structure') or {}).get('trend', 'unknown')}"
            for key, entry in (htf.get("timeframes") or {}).items()
            if entry.get("status") == "ok"
        ],
    ]
    intraday_evidence = [
        f"Intraday bias: {intraday.get('bias')}.",
        *[
            f"{key}: {((entry or {}).get('structure') or {}).get('label', 'structure unavailable')}"
            for key, entry in (intraday.get("timeframes") or {}).items()
            if entry.get("status") == "ok"
        ],
        f"Possible traps observed: {len(intraday.get('possible_traps') or [])}.",
    ]

    base = {
        "exchange": exchange,
        "instrument": ticker,
        "price": _r(price, 2),
        "data_source": source,
        "timestamp": timestamp,
        "timeframe": "1m",
        "direction": direction,
        "entry": entry,
        "entry_zone": levels.get("entry_zone"),
        "stop_loss": stop,
        "target_1": target1,
        "target_2": target2,
        "risk_reward": rr,
        "position_sizing": sizing,
        "estimated_max_loss": sizing.get("estimated_max_loss"),
        "higher_timeframe_evidence": htf_evidence,
        "intraday_evidence": intraday_evidence,
        "execution_evidence": execution,
        "invalidation": decision.get("invalidation"),
        "decision": decision_value,
        "decision_confluence": decision.get("confluence_score"),
        "rule_based": True,
        "disclaimer": "Educational alert, not financial advice. No accuracy is promised.",
    }

    alerts: list[dict[str, Any]] = []

    def publish(alert_type: str, reason: str, **extra: Any) -> None:
        alerts.append({**base, "alert_type": alert_type, "reason": reason, **extra})

    # Risk/decision gates are authoritative. The 1m layer only confirms,
    # delays or labels; it cannot turn a rejection into an entry.
    if decision_value == "NO TRADE":
        publish(
            "NO TRADE",
            "The decision engine rejected the setup; the 1m agent cannot override it.",
        )
    elif price is not None and stop is not None and direction in {"long", "short"}:
        hit_stop = (direction == "long" and price <= float(stop)) or (
            direction == "short" and price >= float(stop)
        )
        hit_t1 = target1 is not None and (
            (direction == "long" and price >= float(target1))
            or (direction == "short" and price <= float(target1))
        )
        hit_t2 = target2 is not None and (
            (direction == "long" and price >= float(target2))
            or (direction == "short" and price <= float(target2))
        )
        if hit_stop:
            publish("STOP-LOSS HIT", f"Price {price} reached the stop {stop}.")
        elif hit_t2:
            publish("TARGET 2 HIT", f"Price {price} reached target 2 {target2}.")
        elif hit_t1:
            publish("TARGET 1 HIT", f"Price {price} reached target 1 {target1}.")
        elif decision_value in {"BUY", "SELL"}:
            expected = BULLISH if direction == "long" else BEARISH
            if execution.get("bias") == expected:
                publish(
                    "ENTRY CONDITION CONFIRMED",
                    "The decision engine permits the trade and 1m momentum confirms it: "
                    + ", ".join(execution.get("reasons") or []),
                )
            elif execution.get("bias") in {BULLISH, BEARISH}:
                publish(
                    "NO TRADE",
                    "1m momentum opposes the permitted direction; wait rather than chase.",
                )
            else:
                publish(
                    "BUY WATCH" if direction == "long" else "SELL WATCH",
                    "The decision engine permits the trade but 1m momentum is not yet aligned.",
                )
        elif decision_value == "WAIT":
            publish(
                "BUY WATCH" if direction == "long" else "SELL WATCH",
                "The decision engine is waiting for alignment; no entry is authorised yet.",
            )
    else:
        publish(
            "NO TRADE",
            "Entry, stop or direction is unavailable; evidence is incomplete.",
        )

    if price is not None and decision.get("invalidation"):
        invalidation = decision.get("invalidation") or ""
        # Only structural levels are parsed; free text is never treated as a price.
        if stop is not None and direction == "long" and price < float(stop):
            publish("SETUP INVALIDATED", invalidation)

    for trap in (intraday.get("possible_traps") or [])[:3]:
        if trap["trap_type"] == "bull_trap":
            publish(
                "POSSIBLE BULL TRAP",
                trap["what_happened"],
                price_level=trap.get("price_level"),
                trap_evidence=trap.get("evidence"),
                volume_sufficient=trap.get("volume_sufficient"),
                reversal_confirmed=trap.get("reversal_confirmed"),
                invalidation=trap.get("invalidation"),
            )
        elif trap["trap_type"] == "bear_trap":
            publish(
                "POSSIBLE BEAR TRAP",
                trap["what_happened"],
                price_level=trap.get("price_level"),
                trap_evidence=trap.get("evidence"),
                volume_sufficient=trap.get("volume_sufficient"),
                reversal_confirmed=trap.get("reversal_confirmed"),
                invalidation=trap.get("invalidation"),
            )
        elif trap["trap_type"] in {"low_volume_breakout", "low_volume_breakdown"}:
            publish(
                "BREAKOUT ALERT" if trap["trap_type"] == "low_volume_breakout" else "BREAKDOWN ALERT",
                trap["what_happened"] + " Volume is not sufficient to trust the break.",
                price_level=trap.get("price_level"),
                volume_sufficient=False,
            )

    # stable dedupe key per alert family and setup
    for alert in alerts:
        alert["dedupe_key"] = "|".join(
            str(part)
            for part in (
                ticker,
                alert["alert_type"],
                alert.get("timeframe"),
                alert.get("direction"),
                _r(alert.get("entry"), 2),
                _r(alert.get("stop_loss"), 2),
            )
        )

    return {
        "agent": "one_minute_live_alert",
        "status": execution.get("status"),
        "timeframe": "1m",
        "bias": execution.get("bias"),
        "execution": execution,
        "alerts": alerts,
        "risk": risk,
        "notes": [
            "The 1m agent respects the decision engine and risk manager; it cannot override a rejection.",
            "No BUY or SELL alert is generated from candle colour alone.",
            "Incomplete or conflicting evidence produces NO TRADE.",
        ],
    }


# ---------------------------------------------------------------------------
# Confluence engine
# ---------------------------------------------------------------------------
def confluence_panel(
    *,
    htf: dict[str, Any],
    intraday: dict[str, Any],
    execution: dict[str, Any],
    decision: dict[str, Any],
) -> dict[str, Any]:
    htf_bias = htf.get("bias")
    intraday_bias = intraday.get("bias")
    execution_bias = (execution.get("execution") or {}).get("bias")
    direction = decision.get("direction")
    expected = BULLISH if direction == "long" else BEARISH if direction == "short" else None

    def agrees(bias: Any) -> bool | None:
        if expected is None or bias in {None, NEUTRAL, "mixed"}:
            return None
        return bias == expected

    htf_agree = agrees(htf_bias)
    intraday_agree = agrees(intraday_bias)
    execution_agree = agrees(execution_bias)
    votes = [value for value in (htf_agree, intraday_agree, execution_agree) if value is not None]
    if not votes:
        alignment = "unknown"
    elif all(votes):
        alignment = "aligned"
    elif not any(votes):
        alignment = "conflicting"
    else:
        alignment = "partial"

    alert_types = [item["alert_type"] for item in execution.get("alerts") or []]
    entry_alerts = {"ENTRY CONDITION CONFIRMED", "BUY WATCH", "SELL WATCH"}
    risk_rejected = decision.get("decision") == "NO TRADE"
    final = "NO TRADE"
    if risk_rejected:
        final = "NO TRADE"
    elif "ENTRY CONDITION CONFIRMED" in alert_types and alignment in {"aligned", "partial"}:
        final = "TRADE CANDIDATE"
    elif entry_alerts & set(alert_types):
        final = "MONITORING"
    elif "STOP-LOSS HIT" in alert_types or "SETUP INVALIDATED" in alert_types:
        final = "INVALIDATED"

    return {
        "engine": "multi_timeframe_confluence",
        "timeframe_relationship": {
            "higher_timeframe": {
                "bias": htf_bias,
                "agrees_with_setup": htf_agree,
                "timeframes": "1Y/1Mo/1W/1D",
            },
            "intraday": {
                "bias": intraday_bias,
                "agrees_with_setup": intraday_agree,
                "timeframes": "15m/5m",
            },
            "execution": {
                "bias": execution_bias,
                "agrees_with_setup": execution_agree,
                "timeframes": "1m",
            },
            "alignment": alignment,
        },
        "alignment": alignment,
        "decision": decision.get("decision"),
        "direction": direction,
        "confluence_score": decision.get("confluence_score"),
        "final_state": final,
        "risk_manager_rejected": risk_rejected,
        "one_minute_can_override": False,
        "summary": (
            f"HTF {htf_bias} / intraday {intraday_bias} / 1m {execution_bias} -> "
            f"{alignment}; decision {decision.get('decision')}; final {final}."
        ),
        "rejection_reasons": decision.get("reasons_against") or [],
        "invalidation": decision.get("invalidation"),
        "notes": [
            "Confluence is a rule checklist, not a probability.",
            "The 1m agent can never override a higher-level risk rejection.",
            "NO TRADE is a valid and frequent outcome.",
        ],
    }


def build_mtf_agents(
    *,
    ticker: str,
    frames: dict[str, pd.DataFrame],
    decision: dict[str, Any],
    source_meta: dict[str, Any] | None = None,
    history_lookup: PatternHistoryLookup | None = None,
    risk: dict[str, float] | None = None,
    exchange: str = "NSE",
) -> dict[str, Any]:
    """Run all three layers and connect them through the confluence engine."""
    htf = higher_timeframe_agent(frames, history_lookup=history_lookup)
    intraday = intraday_agent(frames, history_lookup=history_lookup)
    execution = execution_agent(
        frames.get("1MIN"),
        ticker=ticker,
        decision=decision,
        htf=htf,
        intraday=intraday,
        source_meta=source_meta,
        risk=risk,
        exchange=exchange,
    )
    confluence = confluence_panel(
        htf=htf,
        intraday=intraday,
        execution=execution,
        decision=decision,
    )
    return {
        "ticker": ticker,
        "higher_timeframe": htf,
        "intraday": intraday,
        "execution": execution,
        "confluence": confluence,
        "notes": [
            "Three layers: higher-timeframe structure, intraday candle behaviour, 1m alerts.",
            "All outputs are deterministic evidence, not guarantees or probabilities.",
        ],
    }
