"""Regression tests for timeframe staleness and benchmark mapping."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from app.core.config import get_settings
from app.services.analysis.engine import (
    _frame_entry,
    build_analysis,
    build_frames_from_raw,
    data_quality_report,
)
from app.services.analysis.market_data import MarketDataService, benchmark_for
from app.services.analysis.timeframes import aggregate_minutes, aggregate_period
from tests.analysis_fixtures import make_frame


def test_period_aggregation_freshness_uses_last_observed_bar() -> None:
    now = datetime.now(UTC)
    daily = make_frame(400, freq="D", step=0.3, wobble=0.2)
    yearly = aggregate_period(daily, "YE")
    monthly = aggregate_period(daily, "ME")
    last_daily = pd.Timestamp(daily["timestamp"].iloc[-1]).isoformat()

    year_entry = _frame_entry(yearly, 3, now=now, market_open=True, kind="daily")
    month_entry = _frame_entry(monthly, 18, now=now, market_open=True, kind="daily")

    assert yearly.attrs["last_observed_timestamp"] == last_daily
    assert monthly.attrs["last_observed_timestamp"] == last_daily
    assert year_entry["last_data_timestamp"] == last_daily
    assert month_entry["last_data_timestamp"] == last_daily
    assert year_entry["freshness"] != "STALE"
    assert month_entry["freshness"] != "STALE"
    # The displayed bucket label remains the first bar, and is older.
    assert pd.Timestamp(year_entry["last_candle_timestamp"]) < pd.Timestamp(last_daily)


def test_intraday_aggregation_records_underlying_last_bar() -> None:
    now = datetime.now(UTC)
    five = make_frame(1200, freq="5min")
    hourly = aggregate_minutes(five, 60)
    assert hourly.attrs["last_observed_timestamp"] == pd.Timestamp(
        five["timestamp"].iloc[-1]
    ).isoformat()
    entry = _frame_entry(hourly, 60, now=now, market_open=True, kind="intraday")
    assert entry["last_data_timestamp"] == hourly.attrs["last_observed_timestamp"]
    assert entry["freshness"] in {"LIVE", "DELAYED"}


def test_market_closure_and_holidays_are_not_stale_live_updates() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    # 4.5 days old would have failed the previous 96-hour closed-market limit.
    closed = make_frame(300, freq="5min", end=now - timedelta(days=4, hours=12))
    entry = _frame_entry(closed, 60, now=now, market_open=False, kind="intraday")
    assert entry["stale"] is False
    assert entry["freshness"] == "DELAYED"
    assert "Market closed" in entry["reason"]

    old = make_frame(300, freq="5min", end=now - timedelta(days=8))
    stale = _frame_entry(old, 60, now=now, market_open=False, kind="intraday")
    assert stale["stale"] is True
    assert stale["freshness"] == "STALE"


def test_timezone_conversion_and_stale_detection_for_live_session() -> None:
    ist_end = pd.Timestamp("2026-12-15 09:15", tz="Asia/Kolkata")
    timestamps = pd.date_range(end=ist_end, periods=60, freq="5min")
    frame = pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 1000.0,
        }
    )
    now = datetime(2026, 12, 15, 5, 0, tzinfo=UTC)  # 75 minutes after the last candle
    entry = _frame_entry(frame, 60, now=now, market_open=True, kind="intraday")
    assert entry["last_data_timestamp"] == "2026-12-15T03:45:00+00:00"
    assert entry["age_minutes"] == 75.0
    assert entry["freshness"] == "STALE"


def test_benchmark_choice_is_explicit_for_nifty() -> None:
    ticker, note = benchmark_for("^NSEI")
    assert ticker == "^NSEBANK"
    assert "explicitly identified" in note
    assert benchmark_for("RELIANCE.NS")[0] == "^NSEI"
    assert benchmark_for("^NSEBANK")[0] == "^NSEI"


def test_bundle_loads_benchmark_even_when_analysing_the_benchmark(monkeypatch) -> None:
    service = MarketDataService(get_settings())
    monkeypatch.setattr(service, "get_daily", lambda ticker: make_frame(300, freq="D"))
    monkeypatch.setattr(service, "get_5m", lambda ticker: make_frame(300))
    monkeypatch.setattr(service, "get_1m", lambda ticker: make_frame(300, freq="1min"))
    bundle = service.load_analysis_bundle("^NSEI")
    assert bundle["benchmark"] is not None
    assert bundle["benchmark_ticker"] == "^NSEBANK"
    assert bundle["benchmark"]["ticker"] == "^NSEBANK"
    assert bundle["benchmark"]["five_minute"] is not None


def test_missing_benchmark_reports_exact_provider_error() -> None:
    now = datetime.now(UTC)
    report = data_quality_report(
        {"1D": make_frame(300, freq="D")},
        now=now,
        market_open=True,
        benchmark_frames=None,
        require_benchmark=True,
        benchmark_ticker="^NSEI",
        data_errors={"benchmark_five_minute": "upstream timeout"},
    )
    entry = report["timeframes"]["benchmark_30M"]
    assert entry["freshness"] == "UNAVAILABLE"
    assert entry["benchmark_ticker"] == "^NSEI"
    assert any("upstream timeout" in issue and "30m" in issue for issue in report["issues"])
    assert report["benchmark_ticker"] == "^NSEI"


def test_build_analysis_exposes_benchmark_and_freshness() -> None:
    frames = build_frames_from_raw(
        daily=make_frame(900, freq="D", step=0.3, wobble=0.6),
        five_minute=make_frame(800, step=0.03, wobble=0.1),
        one_minute=make_frame(240, freq="1min", step=0.01, wobble=0.02),
    )
    benchmark = build_frames_from_raw(
        daily=make_frame(900, freq="D", step=0.2, wobble=0.6),
        five_minute=make_frame(800, step=0.02, wobble=0.1),
        one_minute=make_frame(240, freq="1min", step=0.01, wobble=0.02),
    )
    payload = build_analysis(
        "RELIANCE.NS",
        frames=frames,
        benchmark_frames=benchmark,
        market_open=False,
        benchmark_ticker="^NSEI",
        benchmark_note="test note",
    )
    assert payload["benchmark"] == {"ticker": "^NSEI", "note": "test note"}
    assert payload["data_quality"]["benchmark_ticker"] == "^NSEI"
    assert payload["timeframes"]["1Y"]["freshness"] != "STALE"
    assert payload["timeframes"]["1Y"]["last_data_timestamp"]
    assert payload["timeframes"]["5M"]["freshness"] == "DELAYED"
    assert payload["data_quality"]["timeframes"]["benchmark_30M"]["freshness"] in {
        "LIVE",
        "DELAYED",
    }
