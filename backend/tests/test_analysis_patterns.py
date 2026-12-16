"""Candlestick pattern geometry, context and confirmation tests."""

from __future__ import annotations

import pandas as pd

from app.services.analysis.patterns import (
    analyze_latest_candle,
    detect_patterns,
    pattern_summary,
)
from tests.analysis_fixtures import frame_with_candle, make_frame

HAMMER = {"open": 100.0, "high": 100.7, "low": 98.0, "close": 100.5}
SHOOTING_STAR = {"open": 100.0, "high": 102.5, "low": 99.8, "close": 99.9}
MARUBOZU = {"open": 100.0, "high": 103.0, "low": 99.9, "close": 102.9}
DOJI = {"open": 100.0, "high": 101.2, "low": 98.8, "close": 100.05}


def _names(patterns: list[dict]) -> set[str]:
    return {pattern["name"] for pattern in patterns}


def test_hammer_is_detected_with_geometry_context() -> None:
    frame = frame_with_candle(candle=HAMMER, position=50)
    patterns = detect_patterns(frame)
    hammer = next((item for item in patterns if item["name"] == "Hammer"), None)
    assert hammer is not None
    assert hammer["direction"] == "bullish"
    assert hammer["pattern_type"] == "reversal"
    assert hammer["body_to_range"] <= 0.4
    assert hammer["lower_shadow_pct"] >= 0.5
    assert hammer["prior_trend"] == "down"


def test_hammer_is_confirmed_by_the_next_completed_candle() -> None:
    frame = frame_with_candle(candle=HAMMER, position=50)
    frame.loc[51, "open"] = 100.2
    frame.loc[51, "close"] = 101.5
    frame.loc[51, "high"] = 101.7
    frame.loc[51, "low"] = 100.0
    patterns = detect_patterns(frame)
    hammer = next(item for item in patterns if item["name"] == "Hammer")
    assert hammer["confirmation_status"] == "confirmed"
    assert hammer["context_ok"] is True


def test_last_bar_pattern_is_provisional_when_flagged() -> None:
    frame = frame_with_candle(candle=HAMMER, position=-1)
    patterns = detect_patterns(frame, provisional_last=True)
    hammer = next(item for item in patterns if item["name"] == "Hammer")
    assert hammer["confirmation_status"] == "provisional"


def test_shooting_star_is_bearish_reversal() -> None:
    frame = frame_with_candle(candle=SHOOTING_STAR, position=50)
    frame.loc[:49, "close"] = [100 + index * 0.2 for index in range(50)]
    patterns = detect_patterns(frame)
    star = next((item for item in patterns if item["name"] == "Shooting Star"), None)
    assert star is not None
    assert star["direction"] == "bearish"
    assert star["upper_shadow_pct"] >= 0.5


def test_marubozu_requires_ninety_percent_body() -> None:
    frame = frame_with_candle(candle=MARUBOZU, position=50)
    patterns = detect_patterns(frame)
    assert "Bullish Marubozu" in _names(patterns)


def test_bullish_engulfing_requires_full_body_engulf() -> None:
    frame = make_frame(60, start=120.0, step=-0.1)
    frame.loc[50] = {
        "timestamp": frame.loc[50, "timestamp"],
        "open": 101.0,
        "high": 101.2,
        "low": 99.8,
        "close": 100.0,
        "volume": 10_000.0,
    }
    frame.loc[51] = {
        "timestamp": frame.loc[51, "timestamp"],
        "open": 99.9,
        "high": 101.6,
        "low": 99.7,
        "close": 101.4,
        "volume": 10_000.0,
    }
    patterns = detect_patterns(frame)
    assert "Bullish Engulfing" in _names(patterns)


def test_no_patterns_with_too_few_bars() -> None:
    assert detect_patterns(make_frame(2)) == []


def test_pattern_summary_reports_sample_size_and_in_sample_flag() -> None:
    frame = frame_with_candle(rows=80, candle=HAMMER, position=40)
    patterns = detect_patterns(frame)
    summary = pattern_summary(patterns, frame)
    hammer = next(item for item in summary if item["name"] == "Hammer")
    assert hammer["in_sample"] is True
    assert hammer["sample_size"] >= 1
    assert hammer["horizon_bars"] == 3
    assert hammer["directional_hit_rate"] is None or 0.0 <= hammer["directional_hit_rate"] <= 1.0


def test_patterns_do_not_treat_last_bar_as_confirmed_by_default() -> None:
    frame = frame_with_candle(candle=HAMMER, position=-1)
    patterns = detect_patterns(frame)
    hammer = next(item for item in patterns if item["name"] == "Hammer")
    assert hammer["confirmation_status"] == "unconfirmed"
    assert pd.notna(hammer["confirmation_price"])


def test_doji_is_detected_as_neutral_indecision_with_fact_inference_split() -> None:
    frame = frame_with_candle(candle=DOJI, position=50)
    patterns = detect_patterns(frame)
    doji = next((item for item in patterns if item["name"] == "Doji"), None)
    assert doji is not None
    assert doji["pattern_type"] == "indecision"
    assert doji["direction"] == "neutral"
    assert doji["body_to_range"] <= 0.1

    facts = doji["observable_facts"]
    inference = doji["pressure_inference"]
    assert facts["open"] == 100.0
    assert facts["close"] == 100.05
    assert "body" in facts["summary"].lower()
    assert inference["is_inference"] is True
    assert inference["bias"] == "indecision_or_balance"
    assert "inference" in inference["statement"].lower()


def test_analyze_latest_candle_separates_facts_and_inference() -> None:
    frame = frame_with_candle(candle=HAMMER, position=-1)
    latest = analyze_latest_candle(frame, provisional=True)
    assert latest is not None
    assert latest["provisional"] is True
    assert set(["open", "high", "low", "close", "body_size", "upper_wick", "lower_wick", "atr14", "rsi14", "macd_histogram"]).issubset(
        latest["observable_facts"].keys()
    )
    assert latest["pressure_inference"]["is_inference"] is True
    assert latest["pressure_inference"]["bias"] == "buying_pressure_inferred"
