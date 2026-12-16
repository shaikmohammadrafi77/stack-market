"""15-minute market forecast from completed candles only.

This is a transparent, rule-based scenario engine - not a trained model and not
a probability. It never reads a future or forming candle, and it reports no
confidence percentage until an out-of-sample calibration artifact exists.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr, ema, macd, rsi
from app.services.analysis.structure import structure_state
from app.services.analysis.trading_system import prepare_frame
from app.services.analysis.timeframes import TIMEFRAME_LABELS

HORIZON_MINUTES = 15
BASE_TIMEFRAME = "5M"
BASE_BAR_MINUTES = 5
BARS_IN_HORIZON = HORIZON_MINUTES // BASE_BAR_MINUTES


def _r(value: Any, digits: int = 2) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, digits) if math.isfinite(number) else None


def _last(series: pd.Series) -> float | None:
    clean = pd.to_numeric(series, errors="coerce").dropna()
    return _r(clean.iloc[-1]) if len(clean) else None


def _vote(factor: str, observation: str, direction: str) -> dict[str, Any]:
    return {"factor": factor, "observation": observation, "vote": direction}


def forecast_15m(
    frames: dict[str, pd.DataFrame],
    *,
    symbol: str,
    higher_timeframe_direction: str | None = None,
    support: float | None = None,
    resistance: float | None = None,
    news: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Estimate the next 15-minute direction/range with explicit evidence."""
    now = now or datetime.now(UTC)
    base = frames.get(BASE_TIMEFRAME)
    base_meta: dict[str, Any] = {
        "symbol": symbol,
        "horizon_minutes": HORIZON_MINUTES,
        "base_timeframe": BASE_TIMEFRAME,
        "generated_at": now.isoformat(),
        "label": "FORECAST - scenario estimate, not a guaranteed price",
        "confidence": None,
        "confidence_status": "uncalibrated",
        "confidence_note": (
            "No confidence percentage is shown until the forecast is calibrated on "
            "out-of-sample data with a measured error distribution."
        ),
        "lookahead_safe": True,
        "lookahead_note": (
            "Only completed candles at or before the last closed bar are used; the "
            "forming candle is excluded."
        ),
    }
    if base is None or len(base) < 40:
        return {
            **base_meta,
            "status": "unavailable",
            "reason": f"Need at least 40 completed {TIMEFRAME_LABELS[BASE_TIMEFRAME]} candles.",
        }

    prepared = prepare_frame(base, timeframe=BASE_TIMEFRAME, market_open=False, now=now)
    frame = prepared["completed"]
    if len(frame) < 40:
        return {
            **base_meta,
            "status": "unavailable",
            "reason": "Not enough completed base candles after excluding the forming bar.",
        }

    close = frame["close"]
    last_close = float(close.iloc[-1])
    atr_series = atr(frame, 14).dropna()
    atr_value = float(atr_series.iloc[-1]) if len(atr_series) else None
    if atr_value is None or atr_value <= 0:
        return {**base_meta, "status": "unavailable", "reason": "ATR is unavailable."}

    expected_range = atr_value * math.sqrt(BARS_IN_HORIZON)
    ema9 = _last(ema(close, 9))
    ema21 = _last(ema(close, 21))
    hist = _last(macd(close)["histogram"])
    rsi14 = _last(rsi(close, 14))
    structure = structure_state(frame) if len(frame) >= 5 else {"trend": "unknown", "label": "unknown"}
    vol_avg = _last(frame["volume"].rolling(20).mean())
    volume_ratio = (
        _r(float(frame["volume"].iloc[-1]) / vol_avg, 2) if vol_avg and vol_avg > 0 else None
    )

    votes: list[dict[str, Any]] = []

    def add_vote(factor: str, observation: str, direction: str) -> None:
        votes.append(_vote(factor, observation, direction))

    if ema9 is not None and ema21 is not None:
        add_vote(
            "EMA9 vs EMA21",
            f"EMA9 {ema9} is {'above' if ema9 > ema21 else 'below'} EMA21 {ema21}.",
            "bullish" if ema9 > ema21 else "bearish",
        )
    if hist is not None:
        add_vote(
            "MACD histogram",
            f"MACD histogram is {hist}.",
            "bullish" if hist > 0 else "bearish" if hist < 0 else "neutral",
        )
    if rsi14 is not None:
        direction = "bullish" if rsi14 >= 55 else "bearish" if rsi14 <= 45 else "neutral"
        add_vote("RSI(14)", f"RSI(14) is {rsi14}.", direction)
    if structure.get("trend") in {"up", "down"}:
        add_vote(
            "5m structure",
            f"Structure: {structure.get('label')}.",
            "bullish" if structure["trend"] == "up" else "bearish",
        )
    if higher_timeframe_direction in {"up", "bullish", "down", "bearish"}:
        bullish = higher_timeframe_direction in {"up", "bullish"}
        add_vote(
            "Higher-timeframe direction",
            f"Higher timeframe is {higher_timeframe_direction}.",
            "bullish" if bullish else "bearish",
        )
    if support is not None and resistance is not None:
        if last_close > resistance:
            add_vote(
                "Support/resistance",
                f"Price {last_close} is above resistance {resistance}.",
                "bullish",
            )
        elif last_close < support:
            add_vote(
                "Support/resistance",
                f"Price {last_close} is below support {support}.",
                "bearish",
            )
        else:
            add_vote(
                "Support/resistance",
                f"Price is inside the {support}-{resistance} zone.",
                "neutral",
            )
    if volume_ratio is not None:
        add_vote(
            "Volume",
            f"Last volume is {volume_ratio}x its 20-bar average.",
            "neutral" if volume_ratio < 1.2 else ("bullish" if close.iloc[-1] >= close.iloc[-2] else "bearish"),
        )

    score = sum(1 if item["vote"] == "bullish" else -1 if item["vote"] == "bearish" else 0 for item in votes)
    if score >= 2:
        direction = "bullish"
    elif score <= -2:
        direction = "bearish"
    else:
        direction = "neutral"

    if direction == "neutral":
        supporting = [item for item in votes if item["vote"] == "neutral"]
        opposing: list[dict[str, Any]] = []
        mixed = [item for item in votes if item["vote"] in {"bullish", "bearish"}]
    else:
        supporting = [item for item in votes if item["vote"] == direction]
        opposing = [
            item
            for item in votes
            if item["vote"] == ("bearish" if direction == "bullish" else "bullish")
        ]
        mixed = []

    recent_low = float(frame["low"].iloc[-6:].min())
    recent_high = float(frame["high"].iloc[-6:].max())
    invalidation = (
        f"A close below {_r(recent_low)} (or 1.5x ATR below entry) invalidates the bullish scenario."
        if direction == "bullish"
        else f"A close above {_r(recent_high)} (or 1.5x ATR above entry) invalidates the bearish scenario."
        if direction == "bearish"
        else "No directional scenario is active; a close outside the projected range would change the picture."
    )

    high_impact_news = [
        item for item in (news or []) if str(item.get("impact", "")).lower() == "high"
    ]
    news_context = {
        "high_impact_count": len(high_impact_news),
        "items": high_impact_news[:5],
        "effect": (
            "Event risk is elevated; the range may expand beyond the ATR projection."
            if high_impact_news
            else "No high-impact news was supplied."
        ),
        "note": "News is context and event risk, not a mechanical direction vote.",
    }

    return {
        **base_meta,
        "status": "ok",
        "data_timestamp": prepared["last_completed_timestamp"],
        "base_close": _r(last_close),
        "direction": direction,
        "score": int(score),
        "score_note": "Transparent vote count, not a probability.",
        "expected_range": {
            "low": _r(last_close - expected_range),
            "high": _r(last_close + expected_range),
            "width": _r(expected_range * 2),
            "method": f"ATR(14) x sqrt({BARS_IN_HORIZON}) around the last close",
        },
        "bullish_scenario": {
            "potential_direction": "bullish",
            "reference_level": _r(last_close + expected_range),
            "description": "Price drifts toward the upper ATR-projected range edge.",
        },
        "bearish_scenario": {
            "potential_direction": "bearish",
            "reference_level": _r(last_close - expected_range),
            "description": "Price drifts toward the lower ATR-projected range edge.",
        },
        "indicators": {
            "ema9": ema9,
            "ema21": ema21,
            "macd_histogram": hist,
            "rsi14": rsi14,
            "atr14": _r(atr_value),
            "volume_ratio": volume_ratio,
        },
        "supporting_evidence": supporting,
        "opposing_evidence": opposing,
        "mixed_evidence": mixed,
        "all_evidence": votes,
        "invalidation": invalidation,
        "news_context": news_context,
        "data_quality": {
            "status": "DELAYED",
            "reason": (
                "Forecast uses historical completed candles and the configured provider; "
                "it is not a live tick guarantee."
            ),
        },
        "limitations": [
            "ATR range projection assumes recent volatility persists; it can expand abruptly.",
            "Votes are not statistically weighted until out-of-sample calibration exists.",
            "This is not financial advice and does not guarantee any price outcome.",
        ],
    }
