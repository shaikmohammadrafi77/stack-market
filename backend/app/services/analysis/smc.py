"""Advanced price action and Smart Money Concepts from genuine OHLCV.

Every one of the catalogued concepts returns an explicit status:
DETECTED, NOT_DETECTED or UNAVAILABLE. Levels are rounded real values; nothing
is inferred from data the project does not have (no order book, no intent).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr
from app.services.analysis.structure import find_swings, support_resistance
from app.services.analysis.timeframes import MARKET_TIMEZONE, validate_ohlcv

DETECTED = "DETECTED"
NOT_DETECTED = "NOT_DETECTED"
UNAVAILABLE = "UNAVAILABLE"


def _r(value: Any, digits: int = 2) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, digits) if math.isfinite(number) else None


def _concept(
    detected: bool | None,
    evidence: list[str],
    *,
    level: float | None = None,
    data: Any = None,
) -> dict[str, Any]:
    status = (
        UNAVAILABLE
        if detected is None
        else DETECTED
        if detected
        else NOT_DETECTED
    )
    return {
        "detected": detected,
        "status": status,
        "evidence": evidence,
        "level": _r(level),
        "data": data,
    }


def _atr_now(frame: pd.DataFrame) -> float:
    series = atr(frame, 14).dropna()
    if len(series) and float(series.iloc[-1]) > 0:
        return float(series.iloc[-1])
    return max(float(frame["close"].iloc[-1]) * 0.01, 1e-9)


def previous_period_levels(
    df: pd.DataFrame, *, now: datetime | None = None
) -> dict[str, Any]:
    """Previous day/week/month high/low in IST, using real rows only."""
    now = now or datetime.now(UTC)
    local = df["timestamp"].dt.tz_convert(MARKET_TIMEZONE).dt.tz_localize(None)
    now_local = pd.Timestamp(now).tz_convert(MARKET_TIMEZONE).tz_localize(None)
    output: dict[str, Any] = {}
    for name, alias in (("previous_day", "D"), ("previous_week", "W"), ("previous_month", "M")):
        period = local.dt.to_period(alias)
        grouped = df.assign(_period=period).groupby("_period").agg(
            high=("high", "max"), low=("low", "min")
        )
        if grouped.empty:
            output[f"{name}_high"] = _concept(None, ["No candles."])
            output[f"{name}_low"] = _concept(None, ["No candles."])
            continue
        current = now_local.to_period(alias)
        candidates = grouped[grouped.index < current]
        if candidates.empty:
            candidates = grouped.iloc[:-1]
        if candidates.empty:
            output[f"{name}_high"] = _concept(None, ["No completed prior period."])
            output[f"{name}_low"] = _concept(None, ["No completed prior period."])
            continue
        row = candidates.iloc[-1]
        label = name.replace("_", " ")
        output[f"{name}_high"] = _concept(
            True,
            [f"{label} high from the last completed period."],
            level=row["high"],
            data={"value": _r(row["high"]), "period": str(candidates.index[-1])},
        )
        output[f"{name}_low"] = _concept(
            True,
            [f"{label} low from the last completed period."],
            level=row["low"],
            data={"value": _r(row["low"]), "period": str(candidates.index[-1])},
        )
    return output


def session_ranges(
    df: pd.DataFrame, *, now: datetime | None = None
) -> dict[str, Any]:
    """Asian/London/New York ranges in UTC; unavailable when no data exists."""
    now = now or datetime.now(UTC)
    stamps = df["timestamp"].dt.tz_convert("UTC")
    sessions = {
        "asian_session_range": (0, 8),
        "london_session_range": (7, 16),
        "new_york_session_range": (13, 21),
    }
    output: dict[str, Any] = {}
    for name, (start, end) in sessions.items():
        mask = (stamps.dt.hour >= start) & (stamps.dt.hour < end)
        subset = df[mask]
        if subset.empty:
            output[name] = _concept(
                None,
                [f"No candles in the {start:02d}:00-{end:02d}:00 UTC session."],
            )
            continue
        last_day = stamps[mask].dt.date.max()
        subset_stamps = stamps.loc[subset.index]
        day_rows = subset[subset_stamps.dt.date == last_day]
        output[name] = _concept(
            True,
            [f"Session range for {last_day} (UTC)."],
            data={
                "high": _r(day_rows["high"].max()),
                "low": _r(day_rows["low"].min()),
                "session_utc": f"{start:02d}:00-{end:02d}:00",
            },
        )
    return output


def analyze_smc(
    df: pd.DataFrame,
    *,
    timeframe: str = "5M",
    now: datetime | None = None,
    lookback: int = 20,
) -> dict[str, Any]:
    """Evaluate all 39 catalogued price-action / SMC concepts."""
    frame = validate_ohlcv(df).reset_index(drop=True)
    if len(frame) < lookback + 5:
        return {"status": "unavailable", "reason": f"Need at least {lookback + 5} candles."}
    now = now or datetime.now(UTC)
    price = float(frame["close"].iloc[-1])
    atr_value = _atr_now(frame)
    tolerance = atr_value * 0.15
    swings = find_swings(frame)
    highs = swings["highs"]
    lows = swings["lows"]
    sr = support_resistance(frame)
    prior_high = float(frame["high"].iloc[-lookback - 1 : -1].max())
    prior_low = float(frame["low"].iloc[-lookback - 1 : -1].min())
    last = frame.iloc[-1]
    prev = frame.iloc[-2]
    last_range = float(last["high"] - last["low"])
    body = abs(float(last["close"] - last["open"]))
    displacement = last_range > 1.5 * atr_value and body > 0.6 * last_range
    bullish_displacement = bool(displacement and last["close"] > last["open"])
    bearish_displacement = bool(displacement and last["close"] < last["open"])

    concepts: dict[str, Any] = {}

    # --- breakouts and traps ------------------------------------------------
    breakout = bool(price > prior_high)
    breakdown = bool(price < prior_low)
    false_breakout = bool(last["high"] > prior_high and last["close"] < prior_high)
    false_breakdown = bool(last["low"] < prior_low and last["close"] > prior_low)
    recent_bull_trap = bool(
        any(
            frame["high"].iloc[index] > prior_high
            and frame["close"].iloc[index] < prior_high
            and frame["close"].iloc[index + 1 : ].lt(prior_high).any()
            for index in range(max(lookback, len(frame) - 5), len(frame) - 1)
        )
    )
    recent_bear_trap = bool(
        any(
            frame["low"].iloc[index] < prior_low
            and frame["close"].iloc[index] > prior_low
            and frame["close"].iloc[index + 1 : ].gt(prior_low).any()
            for index in range(max(lookback, len(frame) - 5), len(frame) - 1)
        )
    )
    swing_high = float(highs[-1]["price"]) if highs else prior_high
    swing_low = float(lows[-1]["price"]) if lows else prior_low
    sweep_high = bool(last["high"] > swing_high and last["close"] < swing_high)
    sweep_low = bool(last["low"] < swing_low and last["close"] > swing_low)
    grab_high = bool(sweep_high and last["close"] < last["open"])
    grab_low = bool(sweep_low and last["close"] > last["open"])

    concepts["breakout"] = _concept(breakout, [f"Close {_r(price)} vs {lookback}-bar high {_r(prior_high)}."], level=prior_high)
    concepts["breakdown"] = _concept(breakdown, [f"Close {_r(price)} vs {lookback}-bar low {_r(prior_low)}."], level=prior_low)
    concepts["false_breakout"] = _concept(false_breakout, ["High traded above resistance but the close returned below it."], level=prior_high)
    concepts["false_breakdown"] = _concept(false_breakdown, ["Low traded below support but the close returned above it."], level=prior_low)
    concepts["bull_trap"] = _concept(recent_bull_trap, ["Failed upside break followed by a lower close."], level=prior_high)
    concepts["bear_trap"] = _concept(recent_bear_trap, ["Failed downside break followed by a higher close."], level=prior_low)
    concepts["liquidity_sweep"] = _concept(
        bool(sweep_high or sweep_low),
        [f"Swept {'prior high' if sweep_high else 'prior low'} {_r(swing_high if sweep_high else swing_low)} and closed back inside."]
        if (sweep_high or sweep_low)
        else ["No sweep of the latest swing extreme."],
        level=swing_high if sweep_high else swing_low if sweep_low else None,
    )
    concepts["liquidity_grab"] = _concept(
        bool(grab_high or grab_low),
        ["Sweep plus a reversal close." if (grab_high or grab_low) else "No sweep with a reversal close."],
        level=swing_high if grab_high else swing_low if grab_low else None,
    )

    # --- retests ------------------------------------------------------------
    support = float(sr["supports"][0]) if sr["supports"] else None
    resistance = float(sr["resistances"][0]) if sr["resistances"] else None
    support_retest = bool(support is not None and last["low"] <= support + tolerance and last["close"] > support)
    resistance_retest = bool(resistance is not None and last["high"] >= resistance - tolerance and last["close"] < resistance)
    broke_up_recently = bool(any(frame["close"].iloc[index] > prior_high for index in range(max(0, len(frame) - 5), len(frame) - 1)))
    broke_down_recently = bool(any(frame["close"].iloc[index] < prior_low for index in range(max(0, len(frame) - 5), len(frame) - 1)))
    breakout_retest = bool(broke_up_recently and last["low"] <= prior_high <= last["close"])
    failed_retest = bool(
        (broke_up_recently and last["close"] < prior_high)
        or (broke_down_recently and last["close"] > prior_low)
    )
    concepts["support_retest"] = _concept(support_retest, ["Price touched support and closed above it."], level=support)
    concepts["resistance_retest"] = _concept(resistance_retest, ["Price touched resistance and closed below it."], level=resistance)
    concepts["breakout_retest"] = _concept(breakout_retest, ["Broken resistance was retested and held."], level=prior_high)
    concepts["failed_retest"] = _concept(failed_retest, ["A retest failed and price moved back inside the range."], level=prior_high if broke_up_recently else prior_low)

    # --- structure ----------------------------------------------------------
    last_high = highs[-1] if highs else None
    prev_high = highs[-2] if len(highs) >= 2 else None
    last_low = lows[-1] if lows else None
    prev_low = lows[-2] if len(lows) >= 2 else None
    downtrend = bool(
        last_high and prev_high and last_high["price"] < prev_high["price"]
        and last_low and prev_low and last_low["price"] < prev_low["price"]
    )
    uptrend = bool(
        last_high and prev_high and last_high["price"] > prev_high["price"]
        and last_low and prev_low and last_low["price"] > prev_low["price"]
    )
    choch_bull = bool(downtrend and last_high and price > float(last_high["price"]))
    choch_bear = bool(uptrend and last_low and price < float(last_low["price"]))
    bos_bull = bool(uptrend and last_high and price > float(last_high["price"]))
    bos_bear = bool(downtrend and last_low and price < float(last_low["price"]))
    concepts["change_of_character"] = _concept(
        bool(choch_bull or choch_bear),
        [f"Structure shifted {'bullish' if choch_bull else 'bearish'} after a completed leg."]
        if (choch_bull or choch_bear)
        else ["No close through the last opposing swing."],
        level=float(last_high["price"]) if choch_bull and last_high else float(last_low["price"]) if choch_bear and last_low else None,
    )
    concepts["break_of_structure"] = _concept(
        bool(bos_bull or bos_bear),
        [f"Continuation break {'up' if bos_bull else 'down'} beyond the last swing."]
        if (bos_bull or bos_bear)
        else ["No continuation break."],
        level=float(last_high["price"]) if bos_bull and last_high else float(last_low["price"]) if bos_bear and last_low else None,
    )
    concepts["market_structure_shift"] = _concept(
        bool((choch_bull or choch_bear) and displacement),
        ["Structure shift with a displacement candle." if (choch_bull or choch_bear) and displacement else "No shift with displacement."],
    )

    # --- pivots and equality ------------------------------------------------
    concepts["swing_high"] = _concept(bool(highs), [f"{len(highs)} confirmed swing highs."], data=highs[-5:])
    concepts["swing_low"] = _concept(bool(lows), [f"{len(lows)} confirmed swing lows."], data=lows[-5:])
    equal_highs = [
        (highs[i], highs[j])
        for i in range(max(0, len(highs) - 6), len(highs))
        for j in range(i + 1, len(highs))
        if abs(highs[i]["price"] - highs[j]["price"]) <= tolerance
    ]
    equal_lows = [
        (lows[i], lows[j])
        for i in range(max(0, len(lows) - 6), len(lows))
        for j in range(i + 1, len(lows))
        if abs(lows[i]["price"] - lows[j]["price"]) <= tolerance
    ]
    concepts["equal_highs"] = _concept(bool(equal_highs), [f"{len(equal_highs)} equal-high pair(s) within 0.15 ATR."], data=[(a["price"], b["price"]) for a, b in equal_highs[-3:]])
    concepts["equal_lows"] = _concept(bool(equal_lows), [f"{len(equal_lows)} equal-low pair(s) within 0.15 ATR."], data=[(a["price"], b["price"]) for a, b in equal_lows[-3:]])

    # --- order blocks, FVG, imbalance ---------------------------------------
    bullish_blocks: list[dict[str, Any]] = []
    bearish_blocks: list[dict[str, Any]] = []
    fvgs: list[dict[str, Any]] = []
    displacement_bars: list[dict[str, Any]] = []
    start = max(3, len(frame) - 80)
    for index in range(start, len(frame)):
        row = frame.iloc[index]
        bar_range = float(row["high"] - row["low"])
        bar_body = abs(float(row["close"] - row["open"]))
        if bar_range > 1.5 * atr_value and bar_body > 0.6 * bar_range:
            displacement_bars.append(
                {"index": index, "timestamp": pd.Timestamp(row["timestamp"]).isoformat(),
                 "direction": "bullish" if row["close"] > row["open"] else "bearish",
                 "range": _r(bar_range)}
            )
            if row["close"] > row["open"]:
                for back in range(index - 1, max(0, index - 6), -1):
                    candidate = frame.iloc[back]
                    if candidate["close"] < candidate["open"]:
                        zone = {"low": _r(candidate["low"]), "high": _r(candidate["high"]),
                                "timestamp": pd.Timestamp(candidate["timestamp"]).isoformat(),
                                "origin_index": back, "displacement_index": index}
                        if float(frame["low"].iloc[index + 1 :].min() if index + 1 < len(frame) else price) <= float(candidate["high"]):
                            zone["mitigated"] = True
                        if float(frame["close"].iloc[index + 1 :].min() if index + 1 < len(frame) else price) < float(candidate["low"]):
                            zone["invalidated"] = True
                        bullish_blocks.append(zone)
                        break
            else:
                for back in range(index - 1, max(0, index - 6), -1):
                    candidate = frame.iloc[back]
                    if candidate["close"] > candidate["open"]:
                        zone = {"low": _r(candidate["low"]), "high": _r(candidate["high"]),
                                "timestamp": pd.Timestamp(candidate["timestamp"]).isoformat(),
                                "origin_index": back, "displacement_index": index}
                        if float(frame["high"].iloc[index + 1 :].max() if index + 1 < len(frame) else price) >= float(candidate["low"]):
                            zone["mitigated"] = True
                        if float(frame["close"].iloc[index + 1 :].max() if index + 1 < len(frame) else price) > float(candidate["high"]):
                            zone["invalidated"] = True
                        bearish_blocks.append(zone)
                        break
        if index >= 2:
            two = frame.iloc[index - 2]
            if float(row["low"]) > float(two["high"]):
                gap = {"direction": "bullish", "low": _r(two["high"]), "high": _r(row["low"]),
                       "timestamp": pd.Timestamp(row["timestamp"]).isoformat(), "size": _r(float(row["low"]) - float(two["high"]))}
                gap["filled"] = bool(float(frame["low"].iloc[index + 1 :].min() if index + 1 < len(frame) else price) <= float(two["high"]))
                fvgs.append(gap)
            elif float(row["high"]) < float(two["low"]):
                gap = {"direction": "bearish", "low": _r(row["high"]), "high": _r(two["low"]),
                       "timestamp": pd.Timestamp(row["timestamp"]).isoformat(), "size": _r(float(two["low"]) - float(row["high"]))}
                gap["filled"] = bool(float(frame["high"].iloc[index + 1 :].max() if index + 1 < len(frame) else price) >= float(two["low"]))
                fvgs.append(gap)

    active_bull = [zone for zone in bullish_blocks if not zone.get("invalidated")]
    active_bear = [zone for zone in bearish_blocks if not zone.get("invalidated")]
    concepts["order_block"] = _concept(
        bool(bullish_blocks or bearish_blocks),
        [f"{len(bullish_blocks)} bullish and {len(bearish_blocks)} bearish order blocks."],
        data={"bullish": bullish_blocks[-3:], "bearish": bearish_blocks[-3:]},
    )
    concepts["breaker_block"] = _concept(
        bool([zone for zone in bullish_blocks + bearish_blocks if zone.get("invalidated")]),
        ["Invalidated order blocks that can act as breaker blocks."],
    )
    concepts["mitigation_block"] = _concept(
        bool([zone for zone in bullish_blocks + bearish_blocks if zone.get("mitigated")]),
        ["Order blocks that were revisited (mitigated)."],
    )
    concepts["fair_value_gap"] = _concept(bool(fvgs), [f"{len(fvgs)} three-candle gap(s)."], data=fvgs[-5:])
    big_gaps = [gap for gap in fvgs if (gap.get("size") or 0) > 0.2 * atr_value]
    concepts["imbalance"] = _concept(bool(big_gaps), [f"{len(big_gaps)} gap(s) larger than 0.2 ATR."], data=big_gaps[-5:])

    # --- premium / discount / equilibrium -----------------------------------
    window = frame.iloc[-min(50, len(frame)) :]
    range_high = float(window["high"].max())
    range_low = float(window["low"].min())
    midpoint = (range_high + range_low) / 2.0
    position = (price - range_low) / (range_high - range_low) if range_high > range_low else 0.5
    zone = "premium" if position > 0.55 else "discount" if position < 0.45 else "equilibrium"
    concepts["premium_discount"] = _concept(
        True,
        [f"Price is at {position * 100:.1f}% of the recent range ({zone})."],
        level=midpoint,
        data={"range_high": _r(range_high), "range_low": _r(range_low), "zone": zone, "position_pct": _r(position * 100, 2)},
    )
    concepts["equilibrium"] = _concept(True, ["50% of the recent range."], level=midpoint)

    # --- inducement / displacement / zones ----------------------------------
    concepts["inducement"] = _concept(
        bool(equal_highs or equal_lows),
        ["Minor equal highs/lows can act as inducement before a larger level."]
        if (equal_highs or equal_lows)
        else ["No minor equal-extreme cluster detected."],
    )
    concepts["displacement"] = _concept(bool(displacement_bars), [f"{len(displacement_bars)} displacement bar(s) in the last 80 candles."], data=displacement_bars[-5:])
    concepts["supply_zone"] = _concept(bool(active_bear), [f"{len(active_bear)} active bearish supply zone(s)."], data=active_bear[-3:])
    concepts["demand_zone"] = _concept(bool(active_bull), [f"{len(active_bull)} active bullish demand zone(s)."], data=active_bull[-3:])

    # --- previous period and session levels --------------------------------
    concepts.update(previous_period_levels(frame, now=now))
    concepts.update(session_ranges(frame, now=now))

    detected = [name for name, item in concepts.items() if item["status"] == DETECTED]
    unavailable = [name for name, item in concepts.items() if item["status"] == UNAVAILABLE]
    return {
        "status": "ok",
        "timeframe": timeframe,
        "data_timestamp": pd.Timestamp(frame["timestamp"].iloc[-1]).isoformat(),
        "close": _r(price),
        "atr14": _r(atr_value),
        "concept_count": len(concepts),
        "concepts": concepts,
        "summary": {
            "detected": detected,
            "unavailable": unavailable,
            "not_detected": [
                name for name, item in concepts.items() if item["status"] == NOT_DETECTED
            ],
        },
        "notes": [
            "These are observable OHLCV patterns, not proof of intent.",
            "Order-book concepts (icebergs, queue position, absorption) are UNAVAILABLE here.",
            "Session ranges are UTC windows and are UNAVAILABLE when no data exists in that window.",
        ],
    }
