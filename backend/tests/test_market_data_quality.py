"""Tick quality and latency accounting tests (offline, deterministic)."""

from __future__ import annotations

import asyncio

import pytest

from app.core.config import Settings
from app.services.market_data_quality import (
    ACCEPTED,
    ACCEPTED_GAP,
    DUPLICATE,
    INVALID,
    MISSING_TIMESTAMP,
    OUT_OF_ORDER,
    LatencyTracker,
    TickQualityMonitor,
    nearest_rank_percentile,
)
from app.services.upstox_stream_manager import UpstoxStreamManager


def _tick(
    *,
    ticker: str = "RELIANCE.NS",
    trade_ms: int = 1_000,
    price: float = 100.0,
    quantity: int = 5,
    received_ms: int = 1_500,
) -> dict:
    return {
        "ticker": ticker,
        "last_price": price,
        "last_traded_time_ms": trade_ms,
        "last_traded_quantity": quantity,
        "received_at_ms": received_ms,
    }


# ---------------------------------------------------------------------------
# Tick quality
# ---------------------------------------------------------------------------


def test_first_tick_is_accepted() -> None:
    monitor = TickQualityMonitor()

    result = monitor.observe(_tick())

    assert result["status"] == ACCEPTED
    assert result["accepted"] is True


def test_identical_tick_is_a_duplicate_and_not_accepted() -> None:
    monitor = TickQualityMonitor()
    monitor.observe(_tick())

    result = monitor.observe(_tick())

    assert result["status"] == DUPLICATE
    assert result["accepted"] is False


def test_same_timestamp_with_new_price_is_accepted() -> None:
    monitor = TickQualityMonitor()
    monitor.observe(_tick(price=100.0))

    result = monitor.observe(_tick(price=100.5))

    assert result["status"] == ACCEPTED


def test_older_timestamp_is_out_of_order_and_does_not_replace_price() -> None:
    monitor = TickQualityMonitor()
    monitor.observe(_tick(trade_ms=2_000, price=101.0))

    result = monitor.observe(_tick(trade_ms=1_500, price=99.0))

    assert result["status"] == OUT_OF_ORDER
    assert result["accepted"] is False
    assert monitor.summary()["instruments"]["RELIANCE.NS"]["last_price"] == pytest.approx(101.0)


def test_large_interval_is_flagged_as_gap_but_accepted() -> None:
    monitor = TickQualityMonitor(max_gap_ms=5_000)
    monitor.observe(_tick(trade_ms=1_000))

    result = monitor.observe(_tick(trade_ms=7_500))

    assert result["status"] == ACCEPTED_GAP
    assert result["accepted"] is True
    assert result["gap_ms"] == 6_500


def test_non_positive_or_non_finite_price_is_invalid() -> None:
    monitor = TickQualityMonitor()

    for price in (0.0, -5.0, float("nan"), float("inf")):
        result = monitor.observe(_tick(price=price))
        assert result["status"] == INVALID
        assert result["accepted"] is False


def test_missing_exchange_timestamp_is_flagged() -> None:
    monitor = TickQualityMonitor()

    result = monitor.observe(_tick(trade_ms=0))

    assert result["status"] == MISSING_TIMESTAMP
    assert result["accepted"] is True


def test_instruments_are_tracked_independently() -> None:
    monitor = TickQualityMonitor()
    monitor.observe(_tick(ticker="TCS.NS", trade_ms=1_000))
    monitor.observe(_tick(ticker="INFY.NS", trade_ms=5_000))

    result = monitor.observe(_tick(ticker="TCS.NS", trade_ms=1_200))

    assert result["status"] == ACCEPTED
    summary = monitor.summary()
    assert summary["instruments"]["TCS.NS"]["accepted"] == 2
    assert summary["instruments"]["INFY.NS"]["accepted"] == 1


def test_summary_totals_count_every_rejection_reason() -> None:
    monitor = TickQualityMonitor(max_gap_ms=1_000)
    monitor.observe(_tick(trade_ms=1_000))
    monitor.observe(_tick(trade_ms=1_000))  # duplicate
    monitor.observe(_tick(trade_ms=900))  # out of order
    monitor.observe(_tick(trade_ms=3_000))  # gap
    monitor.observe(_tick(price=0.0))  # invalid

    totals = monitor.summary()["totals"]

    assert totals == {
        "accepted": 2,
        "duplicates": 1,
        "out_of_order": 1,
        "gaps": 1,
        "invalid": 1,
        "missing_timestamp": 0,
    }


# ---------------------------------------------------------------------------
# Latency
# ---------------------------------------------------------------------------


def test_nearest_rank_percentile_is_reproducible() -> None:
    values = [float(value) for value in range(1, 101)]

    assert nearest_rank_percentile(values, 50) == 50.0
    assert nearest_rank_percentile(values, 95) == 95.0
    assert nearest_rank_percentile(values, 99) == 99.0
    assert nearest_rank_percentile(values, 100) == 100.0
    assert nearest_rank_percentile([], 95) is None


def test_latency_summary_reports_all_required_statistics() -> None:
    tracker = LatencyTracker()
    for value in (10.0, 20.0, 30.0, 40.0, 100.0):
        tracker.record("backend_processing", value)

    stats = tracker.summary()["stages"]["backend_processing"]

    assert stats["count"] == 5
    assert stats["avg_ms"] == pytest.approx(40.0)
    assert stats["median_ms"] == pytest.approx(30.0)
    assert stats["p95_ms"] == pytest.approx(100.0)
    assert stats["p99_ms"] == pytest.approx(100.0)
    assert stats["max_ms"] == pytest.approx(100.0)
    assert stats["min_ms"] == pytest.approx(10.0)


def test_negative_clock_skew_is_recorded_not_hidden() -> None:
    tracker = LatencyTracker()
    tracker.record("exchange_to_backend", -1200.0)
    tracker.record("exchange_to_backend", 50.0)

    stats = tracker.summary()["stages"]["exchange_to_backend"]

    assert stats["min_ms"] == pytest.approx(-1200.0)
    assert stats["negative_samples"] == 1


def test_latency_buffer_is_bounded() -> None:
    tracker = LatencyTracker(max_samples_per_stage=3)
    for value in range(10):
        tracker.record("client_render", float(value))

    stats = tracker.summary()["stages"]["client_render"]

    assert stats["count"] == 3
    assert stats["min_ms"] == pytest.approx(7.0)
    assert stats["max_ms"] == pytest.approx(9.0)


def test_unknown_stage_is_rejected() -> None:
    tracker = LatencyTracker()
    with pytest.raises(ValueError):
        tracker.record("not_a_stage", 1.0)


# ---------------------------------------------------------------------------
# Stream manager integration
# ---------------------------------------------------------------------------


def _manager_settings() -> Settings:
    return Settings(
        DATA_SOURCE="upstox",
        UPSTOX_ACCESS_TOKEN="",
        UPSTOX_WS_ENABLED=False,
        DATABASE_URL="sqlite:///:memory:",
    )


def test_manager_drops_duplicate_ticks_and_records_latency() -> None:
    async def scenario():
        manager = UpstoxStreamManager(_manager_settings())
        queue = manager.subscribe()
        tick = _tick(trade_ms=2_000, received_ms=2_500)

        await manager.publish(tick)
        await manager.publish(tick)  # duplicate

        first = queue.get_nowait()
        status = manager.status()
        return first, status, queue

    first, status, queue = asyncio.run(scenario())

    assert first["type"] == "tick"  # the accepted tick; the duplicate was dropped
    assert queue.qsize() == 0  # nothing else was broadcast
    assert status["ticks_received"] == 1
    assert status["ticks_rejected"] == 1
    assert status["quality"]["totals"]["duplicates"] == 1
    exchange_stage = status["latency"]["stages"]["exchange_to_backend"]
    assert exchange_stage["count"] == 1
    assert exchange_stage["max_ms"] == pytest.approx(500.0)
    assert status["latency"]["stages"]["backend_processing"]["count"] == 1
