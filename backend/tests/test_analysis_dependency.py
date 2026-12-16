"""Market dependency tests: relative strength, correlation and alignment."""

from __future__ import annotations

import pandas as pd

from app.services.analysis.dependency import (
    analyze_dependency,
    analyze_timeframe_dependency,
)
from tests.analysis_fixtures import make_frame


def _from_closes(timestamps: pd.Series, closes: list[float], volume: float = 10_000.0) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": closes,
            "high": [value + 0.2 for value in closes],
            "low": [value - 0.2 for value in closes],
            "close": closes,
            "volume": [volume] * len(closes),
        }
    )
    return frame


def _paired(stock_extra: float = 0.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    benchmark = make_frame(220, freq="30min", step=0.05, wobble=0.1)
    closes = list(benchmark["close"])
    stock_closes = [
        100.0 + (value - 100.0) * 1.1 + stock_extra * index
        for index, value in enumerate(closes)
    ]
    stock = _from_closes(benchmark["timestamp"], stock_closes)
    return stock, benchmark


def test_identical_moves_show_high_correlation_and_inline_rs() -> None:
    stock, benchmark = _paired()
    result = analyze_timeframe_dependency(stock, benchmark, timeframe="30M")
    assert result["available"] is True
    assert result["correlation"] > 0.9
    assert result["correlation_strength"] == "strong"
    assert result["relative_label"] == "inline"
    assert result["note"].startswith("Correlation describes co-movement")


def test_relative_strength_flags_outperformance() -> None:
    stock, benchmark = _paired(stock_extra=0.25)
    result = analyze_timeframe_dependency(stock, benchmark, timeframe="30M")
    assert result["available"] is True
    assert result["relative_strength_pct"] > 1.0
    assert result["relative_label"] == "outperforming"
    assert result["beta"] is not None


def test_misaligned_timestamps_are_reported_unavailable() -> None:
    stock, _ = _paired()
    benchmark = make_frame(10, freq="30min")
    result = analyze_timeframe_dependency(stock, benchmark, timeframe="30M")
    assert result["available"] is False
    assert "aligned" in result["reason"].lower()


def test_analyze_dependency_aggregates_both_timeframes() -> None:
    stock, benchmark = _paired()
    result = analyze_dependency(
        stock_30m=stock,
        stock_15m=stock,
        benchmark_30m=benchmark,
        benchmark_15m=benchmark,
    )
    assert result["overall"]["available"] is True
    assert result["timeframes"]["30M"]["available"] is True
    assert result["timeframes"]["15M"]["available"] is True
    assert "correlation" in result["note"].lower()


def test_analyze_dependency_without_benchmark_is_explicit() -> None:
    stock, benchmark = _paired()
    result = analyze_dependency(
        stock_30m=stock,
        stock_15m=stock,
        benchmark_30m=make_frame(5, freq="30min"),
        benchmark_15m=make_frame(5, freq="15min"),
    )
    assert result["overall"]["available"] is False
    assert "unavailable" in result["overall"]["reason"].lower()
