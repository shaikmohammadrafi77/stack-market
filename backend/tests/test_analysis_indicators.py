"""Indicator correctness tests (pure functions, no network)."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from app.services.analysis import indicators
from tests.analysis_fixtures import make_frame


def test_sma_returns_nan_until_window_is_warm() -> None:
    series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    result = indicators.sma(series, 3)
    assert math.isnan(result.iloc[0])
    assert math.isnan(result.iloc[1])
    assert result.iloc[2] == pytest.approx(2.0)
    assert result.iloc[4] == pytest.approx(4.0)


def test_sma_rejects_invalid_window() -> None:
    with pytest.raises(ValueError):
        indicators.sma(pd.Series([1.0, 2.0]), 0)


def test_ema_matches_recursive_definition() -> None:
    series = pd.Series([10.0, 11.0, 12.0, 13.0])
    result = indicators.ema(series, 2)
    alpha = 2 / 3
    expected = 10.0
    for value in (11.0, 12.0, 13.0):
        expected = alpha * value + (1 - alpha) * expected
    assert result.iloc[-1] == pytest.approx(expected)


def test_rsi_hits_100_for_uninterrupted_gains() -> None:
    series = pd.Series([100 + index for index in range(30)], dtype=float)
    result = indicators.rsi(series, 14).dropna()
    assert not result.empty
    assert result.iloc[-1] == pytest.approx(100.0)


def test_rsi_is_50_for_flat_prices() -> None:
    series = pd.Series([100.0] * 30)
    result = indicators.rsi(series, 14).dropna()
    assert result.iloc[-1] == pytest.approx(50.0)


def test_atr_and_adx_warm_up_and_stay_finite() -> None:
    frame = make_frame(120)
    atr = indicators.atr(frame, 14).dropna()
    adx = indicators.directional_movement(frame, 14)
    assert atr.iloc[-1] > 0
    assert adx["adx"].dropna().between(0, 100).all()
    assert adx["plus_di"].dropna().ge(0).all()
    assert adx["minus_di"].dropna().ge(0).all()


def test_macd_histogram_is_line_minus_signal() -> None:
    frame = make_frame(200, step=0.3)
    result = indicators.macd(frame["close"])
    last = result.dropna().iloc[-1]
    assert last["histogram"] == pytest.approx(last["macd"] - last["signal"])
    assert last["histogram"] > 0


def test_slope_reports_direction() -> None:
    rising = pd.Series([float(index) for index in range(20)])
    slope = indicators.slope(rising, 5).dropna()
    assert slope.iloc[-1] == pytest.approx(1.0)


def test_rolling_correlation_matches_manual() -> None:
    left = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    right = pd.Series([2.0, 4.0, 6.0, 8.0, 10.0, 12.0])
    result = indicators.rolling_correlation(left, right, 3).dropna()
    assert result.iloc[-1] == pytest.approx(1.0)


def test_last_value_ignores_nan_and_returns_none_when_empty() -> None:
    series = pd.Series([math.nan, 1.0, math.nan])
    assert indicators.last_value(series) == pytest.approx(1.0)
    assert indicators.last_value(pd.Series([math.nan])) is None
