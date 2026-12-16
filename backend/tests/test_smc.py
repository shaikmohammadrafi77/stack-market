"""Tests for the 39-concept SMC / price-action report."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from app.services.analysis.smc import analyze_smc, previous_period_levels, session_ranges
from tests.analysis_fixtures import make_frame

EXPECTED = {
    "breakout", "breakdown", "false_breakout", "false_breakdown", "bull_trap", "bear_trap",
    "liquidity_sweep", "liquidity_grab", "support_retest", "resistance_retest",
    "breakout_retest", "failed_retest", "change_of_character", "break_of_structure",
    "market_structure_shift", "equal_highs", "equal_lows", "swing_high", "swing_low",
    "order_block", "breaker_block", "mitigation_block", "fair_value_gap", "imbalance",
    "premium_discount", "equilibrium", "inducement", "displacement", "supply_zone",
    "demand_zone", "previous_day_high", "previous_day_low", "previous_week_high",
    "previous_week_low", "previous_month_high", "previous_month_low",
    "asian_session_range", "london_session_range", "new_york_session_range",
}


def test_all_catalogued_concepts_are_reported_once() -> None:
    frame = make_frame(400, freq="5min", step=0.5, wobble=0.2)
    report = analyze_smc(frame, timeframe="5M", now=datetime.now(UTC))
    assert report["status"] == "ok"
    assert report["concept_count"] == 39
    assert set(report["concepts"]) == EXPECTED
    for item in report["concepts"].values():
        assert item["status"] in {"DETECTED", "NOT_DETECTED", "UNAVAILABLE"}


def test_breakout_is_detected_on_a_clean_uptrend() -> None:
    frame = make_frame(120, freq="5min", step=0.5, wobble=0.2)
    report = analyze_smc(frame, timeframe="5M")
    assert report["concepts"]["breakout"]["detected"] is True


def test_bullish_fair_value_gap_and_order_block() -> None:
    frame = make_frame(120, freq="5min", step=0.1, wobble=0.2)
    three = len(frame) - 3
    frame.loc[three, ["open", "high", "low", "close"]] = [109.6, 110.0, 109.0, 109.4]
    frame.loc[three + 1, ["open", "high", "low", "close"]] = [110.0, 110.4, 109.8, 110.2]
    frame.loc[three + 2, ["open", "high", "low", "close"]] = [110.6, 114.0, 110.5, 113.8]
    frame.loc[three + 2, "volume"] = 50_000.0
    report = analyze_smc(frame, timeframe="5M")
    gaps = report["concepts"]["fair_value_gap"]
    assert gaps["detected"] is True
    assert any(gap["low"] == 110.0 and gap["high"] == 110.5 for gap in gaps["data"])
    assert report["concepts"]["order_block"]["detected"] is True


def test_market_closure_session_ranges_are_unavailable_not_faked() -> None:
    frame = make_frame(60, freq="5min", step=0.1, wobble=0.2)
    stamps = pd.date_range("2026-12-14 03:45", periods=60, freq="5min", tz="UTC")
    frame["timestamp"] = stamps
    ranges = session_ranges(frame)
    assert ranges["asian_session_range"]["status"] == "DETECTED"
    assert ranges["london_session_range"]["status"] == "DETECTED"
    assert ranges["new_york_session_range"]["status"] == "UNAVAILABLE"


def test_previous_day_levels_match_the_data() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    frame = make_frame(400, freq="5min", step=0.1, wobble=0.2, end=pd.Timestamp(now))
    levels = previous_period_levels(frame, now=now)
    assert levels["previous_day_high"]["status"] == "DETECTED"
    assert levels["previous_day_low"]["status"] == "DETECTED"
    day = frame["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date
    current = pd.Timestamp(now).tz_convert("Asia/Kolkata").date()
    prior_dates = sorted(set(day[day < current]))
    expected = frame[day == prior_dates[-1]]
    assert levels["previous_day_high"]["data"]["value"] == round(float(expected["high"].max()), 2)
    assert levels["previous_day_low"]["data"]["value"] == round(float(expected["low"].min()), 2)
