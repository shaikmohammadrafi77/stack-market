"""Candlestick pattern detection with mandatory context.

Patterns are *evidence*, not guarantees. Geometry is detected on completed bars;
the last bar can be marked provisional when the session candle is still forming.

Every detection and candle snapshot explicitly separates:
- ``observable_facts``: directly measurable OHLC, body/wick ratios, volume,
  ATR, RSI, MACD, prior trend, and support/resistance distances.
- ``pressure_inference``: clearly labelled inference about buying/selling
  pressure (never stated as a fact or guarantee).
"""

from __future__ import annotations

from typing import Any, Final

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr, macd, rsi, volume_sma

REVERSAL: Final[str] = "reversal"
CONTINUATION: Final[str] = "continuation"
INDECISION: Final[str] = "indecision"

BULLISH: Final[str] = "bullish"
BEARISH: Final[str] = "bearish"
NEUTRAL: Final[str] = "neutral"

INFERENCE_NOTE: Final[str] = (
    "Inference only — OHLCV candles cannot directly observe order-book intent."
)


def _level_price(level: Any) -> float | None:
    if isinstance(level, dict):
        value = level.get("price")
    else:
        value = level
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _nearest_level(price: float, levels: list[Any]) -> tuple[float | None, float | None]:
    prices = [value for value in (_level_price(level) for level in levels) if value is not None]
    if not prices:
        return None, None
    nearest = min(prices, key=lambda value: abs(price - value))
    return nearest, abs(price - nearest)


def _safe_round(value: float | None, digits: int = 4) -> float | None:
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)


def _pressure_bias(direction: str) -> str:
    if direction == BULLISH:
        return "buying_pressure_inferred"
    if direction == BEARISH:
        return "selling_pressure_inferred"
    return "indecision_or_balance"


def _default_pressure_statement(direction: str, close_price: float, open_price: float) -> str:
    if direction == BULLISH:
        return (
            "Inference (not certainty): buyers may have absorbed supply and pushed price higher "
            "into the close; requires confirmation on completed bars."
        )
    if direction == BEARISH:
        return (
            "Inference (not certainty): sellers may have absorbed demand and pushed price lower "
            "into the close; requires confirmation on completed bars."
        )
    if close_price > open_price:
        return (
            "Inference (not certainty): slight close above open with small net imbalance; "
            "neither buyers nor sellers demonstrated clear control."
        )
    if close_price < open_price:
        return (
            "Inference (not certainty): slight close below open with small net imbalance; "
            "neither buyers nor sellers demonstrated clear control."
        )
    return (
        "Inference (not certainty): buying and selling pressure appear balanced or indecisive; "
        "await a completed directional break."
    )


def _build_observable_facts(
    *,
    open_val: float,
    high_val: float,
    low_val: float,
    close_val: float,
    volume_val: float,
    body_size: float,
    upper_wick: float,
    lower_wick: float,
    candle_range: float,
    body_ratio: float,
    upper_ratio: float,
    lower_ratio: float,
    atr_val: float | None,
    rsi_val: float | None,
    macd_hist_val: float | None,
    volume_ratio: float | None,
    prior_trend: str,
    nearest_support: float | None,
    nearest_resistance: float | None,
    support_distance: float | None,
    resistance_distance: float | None,
) -> dict[str, Any]:
    rel_vol_text = "n/a" if volume_ratio is None else f"{volume_ratio:.2f}x"
    atr_text = "n/a" if atr_val is None else f"{atr_val:.2f}"
    rsi_text = "n/a" if rsi_val is None else f"{rsi_val:.1f}"
    macd_text = "n/a" if macd_hist_val is None else f"{macd_hist_val:+.4f}"
    sup_text = "n/a" if nearest_support is None else f"{nearest_support:.2f}"
    res_text = "n/a" if nearest_resistance is None else f"{nearest_resistance:.2f}"
    summary = (
        f"O {open_val:.2f} H {high_val:.2f} L {low_val:.2f} C {close_val:.2f}; "
        f"body {body_ratio * 100:.0f}%, upper wick {upper_ratio * 100:.0f}%, "
        f"lower wick {lower_ratio * 100:.0f}%; rel vol {rel_vol_text}; "
        f"ATR14 {atr_text}, RSI14 {rsi_text}, MACD hist {macd_text}; "
        f"prior trend {prior_trend}; S/R {sup_text} / {res_text}."
    )
    return {
        "open": round(open_val, 4),
        "high": round(high_val, 4),
        "low": round(low_val, 4),
        "close": round(close_val, 4),
        "candle_range": round(candle_range, 4),
        "body_size": round(body_size, 4),
        "upper_wick": round(upper_wick, 4),
        "lower_wick": round(lower_wick, 4),
        "body_to_range": round(body_ratio, 4),
        "upper_shadow_pct": round(upper_ratio, 4),
        "lower_shadow_pct": round(lower_ratio, 4),
        "volume": round(volume_val, 4),
        "relative_volume": _safe_round(volume_ratio, 4),
        "atr14": _safe_round(atr_val, 4),
        "rsi14": _safe_round(rsi_val, 2),
        "macd_histogram": _safe_round(macd_hist_val, 4),
        "prior_trend": prior_trend,
        "nearest_support": _safe_round(nearest_support, 4),
        "nearest_resistance": _safe_round(nearest_resistance, 4),
        "nearest_support_distance": _safe_round(support_distance, 4),
        "nearest_resistance_distance": _safe_round(resistance_distance, 4),
        "summary": summary,
    }


def _prior_trend(close: np.ndarray, atr_series: np.ndarray, index: int, lookback: int) -> str:
    start = max(0, index - lookback)
    if index == 0 or index - start < 2:
        return "flat"
    change = close[index - 1] - close[start]
    scale = atr_series[index] if np.isfinite(atr_series[index]) else close[index] * 0.005
    if scale <= 0:
        return "flat"
    if change > 0.5 * scale:
        return "up"
    if change < -0.5 * scale:
        return "down"
    return "flat"


def analyze_latest_candle(
    df: pd.DataFrame,
    *,
    trend_lookback: int = 10,
    volume_window: int = 20,
    support_levels: list[Any] | None = None,
    resistance_levels: list[Any] | None = None,
    provisional: bool = False,
) -> dict[str, Any] | None:
    """Return separated observable facts and inferred pressure for the latest candle."""
    if df is None or df.empty:
        return None

    frame = df.reset_index(drop=True)
    open_ = frame["open"].to_numpy(dtype=float)
    high = frame["high"].to_numpy(dtype=float)
    low = frame["low"].to_numpy(dtype=float)
    close = frame["close"].to_numpy(dtype=float)
    volume = frame["volume"].to_numpy(dtype=float) if "volume" in frame else np.zeros(len(frame))

    candle_range = np.maximum(high - low, 0.0)
    body = np.abs(close - open_)
    upper = high - np.maximum(open_, close)
    lower = np.minimum(open_, close) - low
    body_ratio = np.divide(body, candle_range, out=np.zeros_like(body), where=candle_range > 0)
    upper_ratio = np.divide(upper, candle_range, out=np.zeros_like(upper), where=candle_range > 0)
    lower_ratio = np.divide(lower, candle_range, out=np.zeros_like(lower), where=candle_range > 0)

    atr_series = atr(frame).to_numpy(dtype=float)
    rsi_series = rsi(frame["close"]).to_numpy(dtype=float)
    macd_hist = macd(frame["close"])["histogram"].to_numpy(dtype=float)
    vol_avg = volume_sma(frame["volume"], volume_window).to_numpy(dtype=float)

    i = len(frame) - 1
    avg_vol = vol_avg[i]
    vol_ratio = (
        float(volume[i] / avg_vol) if np.isfinite(avg_vol) and avg_vol > 0 else None
    )
    atr_val = float(atr_series[i]) if np.isfinite(atr_series[i]) else None
    rsi_val = float(rsi_series[i]) if np.isfinite(rsi_series[i]) else None
    hist_val = float(macd_hist[i]) if np.isfinite(macd_hist[i]) else None
    prior = _prior_trend(close, atr_series, i, trend_lookback)
    nearest_sup, sup_dist = _nearest_level(float(close[i]), support_levels or [])
    nearest_res, res_dist = _nearest_level(float(close[i]), resistance_levels or [])

    if body_ratio[i] <= 0.15:
        direction = NEUTRAL
    elif close[i] > open_[i]:
        direction = BULLISH
    elif close[i] < open_[i]:
        direction = BEARISH
    else:
        direction = NEUTRAL

    facts = _build_observable_facts(
        open_val=float(open_[i]),
        high_val=float(high[i]),
        low_val=float(low[i]),
        close_val=float(close[i]),
        volume_val=float(volume[i]),
        body_size=float(body[i]),
        upper_wick=float(upper[i]),
        lower_wick=float(lower[i]),
        candle_range=float(candle_range[i]),
        body_ratio=float(body_ratio[i]),
        upper_ratio=float(upper_ratio[i]),
        lower_ratio=float(lower_ratio[i]),
        atr_val=atr_val,
        rsi_val=rsi_val,
        macd_hist_val=hist_val,
        volume_ratio=vol_ratio,
        prior_trend=prior,
        nearest_support=nearest_sup,
        nearest_resistance=nearest_res,
        support_distance=sup_dist,
        resistance_distance=res_dist,
    )
    return {
        "index": int(i),
        "timestamp": pd.Timestamp(frame.iloc[i]["timestamp"]).isoformat(),
        "provisional": bool(provisional),
        "observable_facts": facts,
        "pressure_inference": {
            "bias": _pressure_bias(direction),
            "statement": _default_pressure_statement(direction, float(close[i]), float(open_[i])),
            "is_inference": True,
            "confidence_note": INFERENCE_NOTE,
        },
    }


def detect_patterns(
    df: pd.DataFrame,
    *,
    trend_lookback: int = 10,
    volume_window: int = 20,
    support_levels: list[Any] | None = None,
    resistance_levels: list[Any] | None = None,
    provisional_last: bool = False,
) -> list[dict[str, Any]]:
    """Return every detected pattern with geometry, context, and fact/inference split.

    The function never drops patterns based on context; it records ``context_ok``
    so downstream logic can use the evidence without treating it as a signal.
    """
    if df is None or len(df) < 3:
        return []

    frame = df.reset_index(drop=True)
    open_ = frame["open"].to_numpy(dtype=float)
    high = frame["high"].to_numpy(dtype=float)
    low = frame["low"].to_numpy(dtype=float)
    close = frame["close"].to_numpy(dtype=float)
    volume = frame["volume"].to_numpy(dtype=float) if "volume" in frame else np.zeros(len(frame))

    candle_range = np.maximum(high - low, 0.0)
    body = np.abs(close - open_)
    upper = high - np.maximum(open_, close)
    lower = np.minimum(open_, close) - low
    body_ratio = np.divide(body, candle_range, out=np.zeros_like(body), where=candle_range > 0)
    upper_ratio = np.divide(upper, candle_range, out=np.zeros_like(upper), where=candle_range > 0)
    lower_ratio = np.divide(lower, candle_range, out=np.zeros_like(lower), where=candle_range > 0)
    bullish = close > open_
    bearish = close < open_

    atr_series = atr(frame).to_numpy(dtype=float)
    rsi_series = rsi(frame["close"]).to_numpy(dtype=float)
    macd_hist = macd(frame["close"])["histogram"].to_numpy(dtype=float)
    vol_avg = volume_sma(frame["volume"], volume_window).to_numpy(dtype=float)
    supports = support_levels or []
    resistances = resistance_levels or []

    results: list[dict[str, Any]] = []

    def prior_trend(index: int) -> str:
        return _prior_trend(close, atr_series, index, trend_lookback)

    def add(
        index: int,
        *,
        name: str,
        pattern_type: str,
        direction: str,
        candles: int,
        description: str,
        inference_text: str | None = None,
    ) -> None:
        price = float(close[index])
        prior = prior_trend(index)
        nearest_sup, support_distance = _nearest_level(price, supports)
        nearest_res, resistance_distance = _nearest_level(price, resistances)
        tolerance = atr_series[index] if np.isfinite(atr_series[index]) else price * 0.01
        near_support = support_distance is not None and support_distance <= max(tolerance * 0.75, 0.0)
        near_resistance = (
            resistance_distance is not None and resistance_distance <= max(tolerance * 0.75, 0.0)
        )

        if direction == NEUTRAL:
            trend_match = prior in {"up", "down"}
            context_ok = bool(trend_match or near_support or near_resistance)
        else:
            expected = "down" if direction == BULLISH else "up"
            trend_match = prior == expected
            if pattern_type == CONTINUATION:
                trend_match = prior == ("up" if direction == BULLISH else "down")
            context_ok = bool(
                trend_match
                or (direction == BULLISH and near_support)
                or (direction == BEARISH and near_resistance)
            )

        avg_volume = vol_avg[index]
        volume_ratio = (
            float(volume[index] / avg_volume)
            if np.isfinite(avg_volume) and avg_volume > 0
            else None
        )
        volume_confirmed = bool(volume_ratio is not None and volume_ratio >= 1.5)
        hist = macd_hist[index]
        hist_val = float(hist) if np.isfinite(hist) else None
        atr_val = float(atr_series[index]) if np.isfinite(atr_series[index]) else None
        rsi_val = float(rsi_series[index]) if np.isfinite(rsi_series[index]) else None
        momentum_confirmed = bool(
            hist_val is not None
            and (
                (direction == BULLISH and hist_val >= 0)
                or (direction == BEARISH and hist_val <= 0)
            )
        )

        if direction == NEUTRAL:
            trigger = float(high[index]) if prior == "down" else float(low[index]) if prior == "up" else float(close[index])
        elif direction == BEARISH:
            trigger = float(np.min(close[index - candles + 1 : index + 1]))
        else:
            trigger = float(np.max(close[index - candles + 1 : index + 1]))

        status = "unconfirmed"
        if index == len(frame) - 1:
            status = "provisional" if provisional_last else "unconfirmed"
        else:
            next_close = close[index + 1]
            if direction == BULLISH and next_close > trigger:
                status = "confirmed"
            elif direction == BEARISH and next_close < trigger:
                status = "confirmed"
            elif direction == NEUTRAL and (next_close > high[index] or next_close < low[index]):
                status = "confirmed"

        facts = _build_observable_facts(
            open_val=float(open_[index]),
            high_val=float(high[index]),
            low_val=float(low[index]),
            close_val=price,
            volume_val=float(volume[index]),
            body_size=float(body[index]),
            upper_wick=float(upper[index]),
            lower_wick=float(lower[index]),
            candle_range=float(candle_range[index]),
            body_ratio=float(body_ratio[index]),
            upper_ratio=float(upper_ratio[index]),
            lower_ratio=float(lower_ratio[index]),
            atr_val=atr_val,
            rsi_val=rsi_val,
            macd_hist_val=hist_val,
            volume_ratio=volume_ratio,
            prior_trend=prior,
            nearest_support=nearest_sup,
            nearest_resistance=nearest_res,
            support_distance=support_distance,
            resistance_distance=resistance_distance,
        )

        inference = {
            "bias": _pressure_bias(direction),
            "statement": inference_text
            or _default_pressure_statement(direction, price, float(open_[index])),
            "is_inference": True,
            "confidence_note": INFERENCE_NOTE,
        }

        timestamp = frame.iloc[index]["timestamp"]
        results.append(
            {
                "index": int(index),
                "timestamp": pd.Timestamp(timestamp).isoformat(),
                "name": name,
                "pattern_type": pattern_type,
                "direction": direction,
                "candle_count": candles,
                "body_to_range": round(float(body_ratio[index]), 4),
                "upper_shadow_pct": round(float(upper_ratio[index]), 4),
                "lower_shadow_pct": round(float(lower_ratio[index]), 4),
                "prior_trend": prior,
                "trend_context_ok": bool(trend_match),
                "nearest_support_distance": _safe_round(support_distance, 4),
                "nearest_resistance_distance": _safe_round(resistance_distance, 4),
                "near_support": bool(near_support),
                "near_resistance": bool(near_resistance),
                "context_ok": context_ok,
                "volume_ratio": _safe_round(volume_ratio, 4),
                "volume_confirmed": volume_confirmed,
                "momentum_confirmed": momentum_confirmed,
                "confirmation_status": status,
                "confirmation_price": round(trigger, 4),
                "description": description,
                "observable_facts": facts,
                "pressure_inference": inference,
            }
        )

    for i in range(2, len(frame)):
        # --- indecision (Doji) ---
        if candle_range[i] > 0 and body_ratio[i] <= 0.1:
            add(
                i,
                name="Doji",
                pattern_type=INDECISION,
                direction=NEUTRAL,
                candles=1,
                description="Observed: open and close are nearly equal (body <= 10% of candle range).",
                inference_text=(
                    "Inference (not certainty): buying and selling pressure were roughly balanced "
                    "over this bar; wait for a completed close beyond the candle high or low."
                ),
            )

        # --- single-candle reversals ---
        if lower[i] >= 2.0 * body[i] and upper_ratio[i] <= 0.4 and body_ratio[i] <= 0.4:
            if close[i] >= open_[i]:
                add(
                    i,
                    name="Hammer",
                    pattern_type=REVERSAL,
                    direction=BULLISH,
                    candles=1,
                    description="Observed: long lower shadow (>= 2x body) with a small body near the high.",
                    inference_text=(
                        "Inference (not certainty): intrabar selling pushed price down before buyers "
                        "recovered most of the drop into the close."
                    ),
                )
            else:
                add(
                    i,
                    name="Hanging Man",
                    pattern_type=REVERSAL,
                    direction=BEARISH,
                    candles=1,
                    description="Observed: long lower shadow (>= 2x body) with a bearish close near the high.",
                    inference_text=(
                        "Inference (not certainty): selling tested lower levels after an advance, "
                        "hinting that supply may be emerging."
                    ),
                )
        if upper[i] >= 2.0 * body[i] and lower_ratio[i] <= 0.4 and body_ratio[i] <= 0.4:
            if close[i] <= open_[i]:
                add(
                    i,
                    name="Shooting Star",
                    pattern_type=REVERSAL,
                    direction=BEARISH,
                    candles=1,
                    description="Observed: long upper shadow (>= 2x body) with a small body near the low.",
                    inference_text=(
                        "Inference (not certainty): intrabar rally met selling pressure that pushed "
                        "price back down near the session low."
                    ),
                )
            else:
                add(
                    i,
                    name="Inverted Hammer",
                    pattern_type=REVERSAL,
                    direction=BULLISH,
                    candles=1,
                    description="Observed: long upper shadow (>= 2x body) with a small bullish body near the low.",
                    inference_text=(
                        "Inference (not certainty): buyers probed higher prices after a decline, "
                        "though sellers pulled price back before the close."
                    ),
                )

        # --- two-candle reversals ---
        if bearish[i - 1] and bullish[i]:
            if close[i] > open_[i - 1] and open_[i] < close[i - 1]:
                add(
                    i,
                    name="Bullish Engulfing",
                    pattern_type=REVERSAL,
                    direction=BULLISH,
                    candles=2,
                    description="Observed: bullish body spans outside the prior bearish body.",
                    inference_text=(
                        "Inference (not certainty): buying demand overwhelmed the prior bar's "
                        "selling range."
                    ),
                )
            midpoint = (open_[i - 1] + close[i - 1]) / 2.0
            if open_[i] < close[i - 1] and close[i] > midpoint and close[i] < open_[i - 1]:
                add(
                    i,
                    name="Piercing Pattern",
                    pattern_type=REVERSAL,
                    direction=BULLISH,
                    candles=2,
                    description="Observed: opens below prior close and closes above prior body midpoint.",
                    inference_text=(
                        "Inference (not certainty): early selling weakness was countered by buying "
                        "into the upper half of the previous candle."
                    ),
                )
        if bullish[i - 1] and bearish[i]:
            if close[i] < open_[i - 1] and open_[i] > close[i - 1]:
                add(
                    i,
                    name="Bearish Engulfing",
                    pattern_type=REVERSAL,
                    direction=BEARISH,
                    candles=2,
                    description="Observed: bearish body spans outside the prior bullish body.",
                    inference_text=(
                        "Inference (not certainty): selling pressure overwhelmed the prior bar's "
                        "buying range."
                    ),
                )
            midpoint = (open_[i - 1] + close[i - 1]) / 2.0
            if open_[i] > close[i - 1] and close[i] < midpoint and close[i] > open_[i - 1]:
                add(
                    i,
                    name="Dark Cloud Cover",
                    pattern_type=REVERSAL,
                    direction=BEARISH,
                    candles=2,
                    description="Observed: opens above prior close and closes below prior body midpoint.",
                    inference_text=(
                        "Inference (not certainty): initial buying strength faded as sellers pushed "
                        "price into the lower half of the previous candle."
                    ),
                )

        # --- tweezer tops/bottoms ---
        atr_now = atr_series[i] if np.isfinite(atr_series[i]) else close[i] * 0.01
        if abs(low[i] - low[i - 1]) <= 0.15 * max(atr_now, 1e-9):
            if bullish[i] and prior_trend(i - 1) == "down":
                add(
                    i,
                    name="Tweezer Bottom",
                    pattern_type=REVERSAL,
                    direction=BULLISH,
                    candles=2,
                    description="Observed: two consecutive lows align within 0.15x ATR followed by a bullish close.",
                    inference_text=(
                        "Inference (not certainty): repeated defence near the same low suggests "
                        "buying interest at that zone."
                    ),
                )
        if abs(high[i] - high[i - 1]) <= 0.15 * max(atr_now, 1e-9):
            if bearish[i] and prior_trend(i - 1) == "up":
                add(
                    i,
                    name="Tweezer Top",
                    pattern_type=REVERSAL,
                    direction=BEARISH,
                    candles=2,
                    description="Observed: two consecutive highs align within 0.15x ATR followed by a bearish close.",
                    inference_text=(
                        "Inference (not certainty): repeated rejection near the same high suggests "
                        "selling supply at that zone."
                    ),
                )

        # --- three-candle stars ---
        if i >= 2:
            first_body = body[i - 2]
            if bearish[i - 2] and body_ratio[i - 2] >= 0.5 and body_ratio[i - 1] <= 0.3:
                midpoint = (open_[i - 2] + close[i - 2]) / 2.0
                if bullish[i] and close[i] > midpoint and first_body > body[i - 1]:
                    add(
                        i,
                        name="Morning Star",
                        pattern_type=REVERSAL,
                        direction=BULLISH,
                        candles=3,
                        description="Observed: bearish bar, small middle body, then bullish close above first midpoint.",
                        inference_text=(
                            "Inference (not certainty): downward momentum paused in the middle bar "
                            "and buyers reclaimed control on bar three."
                        ),
                    )
            if bullish[i - 2] and body_ratio[i - 2] >= 0.5 and body_ratio[i - 1] <= 0.3:
                midpoint = (open_[i - 2] + close[i - 2]) / 2.0
                if bearish[i] and close[i] < midpoint and first_body > body[i - 1]:
                    add(
                        i,
                        name="Evening Star",
                        pattern_type=REVERSAL,
                        direction=BEARISH,
                        candles=3,
                        description="Observed: bullish bar, small middle body, then bearish close below first midpoint.",
                        inference_text=(
                            "Inference (not certainty): upward momentum paused in the middle bar "
                            "and sellers took control on bar three."
                        ),
                    )

        # --- continuation patterns ---
        if body_ratio[i] >= 0.9:
            is_bull = bool(bullish[i])
            add(
                i,
                name="Bullish Marubozu" if is_bull else "Bearish Marubozu",
                pattern_type=CONTINUATION,
                direction=BULLISH if is_bull else BEARISH,
                candles=1,
                description="Observed: body accounts for >= 90% of the full high-low range.",
                inference_text=(
                    "Inference (not certainty): sustained buying pressure from open to close."
                    if is_bull
                    else "Inference (not certainty): sustained selling pressure from open to close."
                ),
            )

        if i >= 4 and bullish[i - 4] and body_ratio[i - 4] >= 0.5:
            middle_ok = True
            for j in range(i - 3, i):
                if not (bearish[j] and low[i - 4] <= high[j] and high[i - 4] >= low[j]):
                    middle_ok = False
                    break
            if middle_ok and bullish[i] and close[i] > close[i - 4]:
                add(
                    i,
                    name="Rising Three Methods",
                    pattern_type=CONTINUATION,
                    direction=BULLISH,
                    candles=5,
                    description="Observed: bullish bar, three smaller contained pullbacks, then close above bar 1.",
                    inference_text=(
                        "Inference (not certainty): brief profit-taking failed to break prior demand "
                        "before buyers resumed the advance."
                    ),
                )
        if i >= 4 and bearish[i - 4] and body_ratio[i - 4] >= 0.5:
            middle_ok = True
            for j in range(i - 3, i):
                if not (bullish[j] and low[i - 4] <= high[j] and high[i - 4] >= low[j]):
                    middle_ok = False
                    break
            if middle_ok and bearish[i] and close[i] < close[i - 4]:
                add(
                    i,
                    name="Falling Three Methods",
                    pattern_type=CONTINUATION,
                    direction=BEARISH,
                    candles=5,
                    description="Observed: bearish bar, three smaller contained bounces, then close below bar 1.",
                    inference_text=(
                        "Inference (not certainty): brief bounce failed to overcome prior supply "
                        "before sellers resumed the decline."
                    ),
                )

        if i >= 2:
            if (
                bullish[i]
                and bullish[i - 1]
                and bullish[i - 2]
                and close[i] > close[i - 1] > close[i - 2]
                and open_[i] <= close[i - 1]
                and upper_ratio[i] <= 0.3
                and upper_ratio[i - 1] <= 0.3
                and upper_ratio[i - 2] <= 0.3
            ):
                add(
                    i,
                    name="Three White Soldiers",
                    pattern_type=CONTINUATION,
                    direction=BULLISH,
                    candles=3,
                    description="Observed: three consecutive higher bullish closes with small upper shadows.",
                    inference_text=(
                        "Inference (not certainty): steady multi-bar buying demand with limited "
                        "intrabar rejection at highs."
                    ),
                )
            if (
                bearish[i]
                and bearish[i - 1]
                and bearish[i - 2]
                and close[i] < close[i - 1] < close[i - 2]
                and open_[i] >= close[i - 1]
                and lower_ratio[i] <= 0.3
                and lower_ratio[i - 1] <= 0.3
                and lower_ratio[i - 2] <= 0.3
            ):
                add(
                    i,
                    name="Three Black Crows",
                    pattern_type=CONTINUATION,
                    direction=BEARISH,
                    candles=3,
                    description="Observed: three consecutive lower bearish closes with small lower shadows.",
                    inference_text=(
                        "Inference (not certainty): steady multi-bar selling supply with limited "
                        "intrabar support at lows."
                    ),
                )

    return results


def pattern_summary(
    detections: list[dict[str, Any]],
    df: pd.DataFrame,
    *,
    horizon_bars: int = 3,
) -> list[dict[str, Any]]:
    """Descriptive in-sample forward statistics per pattern (not a forecast)."""
    if not detections or df is None or df.empty:
        return []

    close = df["close"].to_numpy(dtype=float)
    buckets: dict[tuple[str, str], list[int]] = {}
    for item in detections:
        key = (str(item["name"]), str(item["direction"]))
        buckets.setdefault(key, []).append(int(item["index"]))

    summaries: list[dict[str, Any]] = []
    for (name, direction), indices in buckets.items():
        hits = 0
        returns: list[float] = []
        for index in indices:
            future = index + horizon_bars
            if future >= len(close) or close[index] <= 0:
                continue
            change = (close[future] - close[index]) / close[index]
            returns.append(float(change))
            if (direction == BULLISH and change > 0) or (direction == BEARISH and change < 0):
                hits += 1
        samples = len(returns)
        hit_rate = (
            round(hits / samples, 4)
            if samples and direction in {BULLISH, BEARISH}
            else None
        )
        summaries.append(
            {
                "name": name,
                "direction": direction,
                "sample_size": samples,
                "directional_hit_rate": hit_rate,
                "mean_forward_return_pct": (
                    round(float(np.mean(returns)) * 100.0, 4) if returns else None
                ),
                "horizon_bars": horizon_bars,
                "in_sample": True,
            }
        )
    return sorted(summaries, key=lambda item: (-int(item["sample_size"]), item["name"]))
