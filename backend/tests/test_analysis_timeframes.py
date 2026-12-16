"""Timeframe registry, aggregation and candle-integrity tests."""

from __future__ import annotations

import pandas as pd
import pytest

from app.services.analysis.timeframes import (
    CandleValidationError,
    aggregate_minutes,
    aggregate_period,
    annotate_candle_state,
    build_frames,
    ensure_timeframe,
    validate_ohlcv,
)
from tests.analysis_fixtures import make_frame


def test_validate_rejects_missing_columns() -> None:
    frame = make_frame(10).drop(columns=["volume"])
    with pytest.raises(CandleValidationError):
        validate_ohlcv(frame)


def test_validate_rejects_inconsistent_high_low() -> None:
    frame = make_frame(10)
    frame.loc[3, "high"] = frame.loc[3, "low"] - 1
    with pytest.raises(CandleValidationError):
        validate_ohlcv(frame)


def test_validate_drops_duplicates_keeping_last() -> None:
    frame = make_frame(5)
    duplicate = frame.iloc[[4]].copy()
    duplicate.loc[:, "volume"] = 777.0
    merged = pd.concat([frame, duplicate], ignore_index=True)
    cleaned = validate_ohlcv(merged)
    assert len(cleaned) == 5
    assert float(cleaned["volume"].iloc[-1]) == pytest.approx(777.0)


def test_validate_drops_rows_without_close() -> None:
    frame = make_frame(5)
    frame.loc[2, "close"] = float("nan")
    cleaned = validate_ohlcv(frame)
    assert len(cleaned) == 4


def test_validate_enforces_minimum_rows() -> None:
    with pytest.raises(CandleValidationError):
        validate_ohlcv(make_frame(5), min_rows=10)


def test_aggregate_minutes_ohlcv_is_exact() -> None:
    frame = make_frame(12)  # 12 x 5m bars = four aligned 15m buckets
    frame["timestamp"] = pd.date_range(
        "2026-01-05 09:15:00+00:00", periods=12, freq="5min"
    )
    aggregated = aggregate_minutes(frame, 15)
    assert len(aggregated) == 4
    first = aggregated.iloc[0]
    source = frame.iloc[0:3]
    assert float(first["open"]) == pytest.approx(float(source["open"].iloc[0]))
    assert float(first["high"]) == pytest.approx(float(source["high"].max()))
    assert float(first["low"]) == pytest.approx(float(source["low"].min()))
    assert float(first["close"]) == pytest.approx(float(source["close"].iloc[-1]))
    assert float(first["volume"]) == pytest.approx(float(source["volume"].sum()))


def test_aggregate_drops_empty_buckets_instead_of_filling() -> None:
    frame = make_frame(6)
    frame["timestamp"] = pd.date_range(
        "2026-01-05 09:15:00+00:00", periods=6, freq="5min"
    )
    gap = pd.concat([frame.iloc[:2], frame.iloc[4:]], ignore_index=True)
    aggregated = aggregate_minutes(gap, 5)
    assert len(aggregated) == len(gap)
    assert not any(aggregated["close"].isna())


def test_aggregate_period_weekly_uses_first_open_and_last_close() -> None:
    daily = make_frame(15, freq="D")
    daily["timestamp"] = pd.date_range("2026-01-05", periods=15, freq="D", tz="UTC")
    weekly = aggregate_period(daily, "W-FRI")
    assert len(weekly) == 3
    first_week = weekly.iloc[0]
    assert float(first_week["open"]) == pytest.approx(float(daily["open"].iloc[0]))
    assert float(first_week["close"]) == pytest.approx(float(daily["close"].iloc[4]))
    assert float(first_week["volume"]) == pytest.approx(float(daily["volume"].iloc[0:5].sum()))


def test_build_frames_creates_all_nine_and_flags_aggregation() -> None:
    daily = make_frame(400, freq="D")
    five = make_frame(400)
    one = make_frame(200, freq="1min")
    frames = build_frames(daily=daily, five_minute=five, one_minute=one)
    assert set(frames) == {"1Y", "1MO", "1W", "1D", "1H", "30M", "15M", "5M", "1MIN"}
    assert frames["1H"].attrs.get("aggregation_minutes") == 60
    assert frames["1MO"].attrs.get("aggregation_period") == "ME"


def test_aggregate_minutes_aligns_to_nse_session_open() -> None:
    frame = make_frame(24)  # 24 x 5m = two hours
    frame["timestamp"] = pd.date_range(
        "2026-01-05 09:15", periods=24, freq="5min", tz="Asia/Kolkata"
    ).tz_convert("UTC")

    hourly = aggregate_minutes(frame, 60)

    assert len(hourly) == 2
    starts = [
        pd.Timestamp(value).tz_convert("Asia/Kolkata").strftime("%H:%M")
        for value in hourly["timestamp"]
    ]
    assert starts == ["09:15", "10:15"]


def test_annotate_marks_only_forming_intraday_candle() -> None:
    frame = make_frame(3)
    frame["timestamp"] = pd.date_range(
        "2026-01-05 09:15", periods=3, freq="5min", tz="Asia/Kolkata"
    ).tz_convert("UTC")
    now = pd.Timestamp("2026-01-05 09:21", tz="Asia/Kolkata")

    marked = annotate_candle_state(frame, "5M", now=now, market_open=True)

    assert marked["completed"].tolist() == [True, False, False]
    assert marked.attrs["forming_rows"] == 2


def test_annotate_daily_forming_only_while_market_open() -> None:
    daily = make_frame(3, freq="D")
    daily["timestamp"] = pd.date_range(
        "2026-01-05", periods=3, freq="D", tz="Asia/Kolkata"
    ).tz_convert("UTC")
    now = pd.Timestamp("2026-01-07 11:00", tz="Asia/Kolkata")

    open_market = annotate_candle_state(daily, "1D", now=now, market_open=True)
    closed_market = annotate_candle_state(daily, "1D", now=now, market_open=False)

    assert open_market["completed"].tolist() == [True, True, False]
    assert closed_market["completed"].all()


def test_annotate_supports_all_nine_timeframes() -> None:
    frames = build_frames(
        daily=make_frame(400, freq="D"),
        five_minute=make_frame(400),
        one_minute=make_frame(200, freq="1min"),
    )
    now = pd.Timestamp.now(tz="UTC")

    for key, frame in frames.items():
        marked = annotate_candle_state(frame, key, now=now, market_open=True)
        assert "completed" in marked.columns, key
        assert marked.attrs["timeframe"] == key


def test_ensure_timeframe_normalizes_aliases_and_rejects_unknown() -> None:
    assert ensure_timeframe("1h") == "1H"
    assert ensure_timeframe("1m") == "1MO"
    assert ensure_timeframe("1MIN") == "1MIN"
    with pytest.raises(ValueError):
        ensure_timeframe("2H")
