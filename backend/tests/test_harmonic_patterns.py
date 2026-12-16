"""Tests for harmonic XABCD detection."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.services.analysis.harmonic_patterns import (
    detect_harmonics,
    supported_harmonic_patterns,
)


def zigzag_frame(prices: list[float], bars: int = 8, tail: int = 3) -> pd.DataFrame:
    lead = prices[0] + (0.5 if prices[1] > prices[0] else -0.5)
    path: list[float] = [lead] * 3
    for index in range(len(prices) - 1):
        path.extend(np.linspace(prices[index], prices[index + 1], bars, endpoint=False))
    path.append(prices[-1])
    direction = 1 if prices[-1] < prices[-2] else -1
    for step in range(1, tail + 1):
        path.append(prices[-1] + direction * 0.2 * step)
    close = np.array(path, dtype=float)
    open_ = np.r_[close[0], close[:-1]]
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=len(close), freq="D", tz="UTC"),
            "open": open_,
            "high": np.maximum(open_, close) + 0.05,
            "low": np.minimum(open_, close) - 0.05,
            "close": close,
            "volume": 1000.0,
        }
    )


def test_all_eleven_harmonic_names_are_registered() -> None:
    names = supported_harmonic_patterns()
    assert len(names) == 11
    assert {
        "Gartley",
        "Bat",
        "Butterfly",
        "Crab",
        "Deep Crab",
        "Shark",
        "Cypher",
        "ABCD",
        "Three Drives",
        "Alternate Bat",
        "Five-Zero",
    } == set(names)


def test_bullish_gartley_is_detected_with_explicit_levels() -> None:
    # X low, A high, B low, C high, D low with Gartley ratios.
    frame = zigzag_frame([100.0, 110.0, 103.82, 107.64, 102.14])
    results = detect_harmonics(frame, timeframe="1D")
    assert results
    gartley = next((item for item in results if item["name"] == "Gartley"), None)
    assert gartley is not None, [item["name"] for item in results]
    assert gartley["direction"] == "bullish"
    assert gartley["status"] in {"FORMING", "CONFIRMED", "FAILED", "INVALIDATED"}
    assert gartley["confirmation_level"] > gartley["invalidation_level"]
    assert len(gartley["points"]) == 5
    assert gartley["prz"][0] < gartley["prz"][1]
    assert gartley["historical_examples"] == []


def test_bearish_mirror_is_detected() -> None:
    frame = zigzag_frame([200.0, 190.0, 196.18, 192.36, 197.86])
    results = detect_harmonics(frame, timeframe="1D")
    assert results
    assert any(item["direction"] == "bearish" for item in results)


def test_short_history_returns_no_harmonics() -> None:
    frame = zigzag_frame([100.0, 110.0, 103.82])
    assert detect_harmonics(frame) == []
