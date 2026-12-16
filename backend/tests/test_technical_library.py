"""Deterministic unit tests for the technical and risk library."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.services.analysis.technical_library import (
    accumulation_distribution,
    atr_position_size,
    beta_alpha,
    cci,
    chaikin_money_flow,
    conditional_value_at_risk,
    donchian_channels,
    fibonacci_extension,
    fibonacci_retracement,
    historical_volatility,
    hma,
    ichimoku,
    kelly_criterion,
    keltner_channels,
    max_drawdown,
    momentum,
    money_flow_index,
    monte_carlo_risk,
    parabolic_sar,
    pivot_points,
    portfolio_heat,
    rate_of_change,
    relative_volume,
    sharpe_ratio,
    sortino_ratio,
    stochastic,
    stochastic_rsi,
    supertrend,
    value_at_risk,
    volume_oscillator,
    williams_r,
    wma,
)


def ohlcv(rows: int = 160) -> pd.DataFrame:
    rng = np.random.default_rng(11)
    close = 100 + np.cumsum(rng.normal(0.05, 0.8, rows))
    open_ = close - rng.normal(0, 0.3, rows)
    high = np.maximum(open_, close) + rng.uniform(0.1, 0.8, rows)
    low = np.minimum(open_, close) - rng.uniform(0.1, 0.8, rows)
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=rows, freq="5min", tz="UTC"),
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": rng.integers(500, 5000, rows).astype(float),
        }
    )


def test_moving_averages_and_channels() -> None:
    assert wma(pd.Series([1.0, 2.0, 3.0]), 3).iloc[-1] == pytest.approx(14 / 6)
    frame = ohlcv()
    hull = hma(frame["close"], 16).dropna()
    assert len(hull) and np.isfinite(hull.iloc[-1])
    donchian = donchian_channels(frame, 20).dropna()
    assert (donchian["upper"] >= donchian["middle"]).all()
    assert (donchian["middle"] >= donchian["lower"]).all()
    keltner = keltner_channels(frame).dropna()
    assert (keltner["upper"] > keltner["middle"]).all()
    assert (keltner["middle"] > keltner["lower"]).all()


def test_oscillators_are_bounded() -> None:
    frame = ohlcv()
    k = stochastic(frame).dropna()
    assert k["k"].between(0, 100).all()
    stoch_rsi = stochastic_rsi(frame["close"]).dropna()
    assert stoch_rsi["k"].between(0, 100).all()
    assert williams_r(frame).dropna().between(-100, 0).all()
    assert money_flow_index(frame).dropna().between(0, 100).all()
    assert np.isfinite(cci(frame).dropna().iloc[-1])
    assert chaikin_money_flow(frame).dropna().between(-1, 1).all()


def test_volume_and_momentum_math() -> None:
    frame = pd.DataFrame({"volume": [10.0, 10.0, 20.0]})
    assert relative_volume(frame, 2).iloc[-1] == pytest.approx(20 / 15)
    assert np.isfinite(volume_oscillator(ohlcv()).dropna().iloc[-1])
    close = pd.Series([100.0, 110.0])
    assert rate_of_change(close, 1).iloc[-1] == pytest.approx(10.0)
    assert momentum(close, 1).iloc[-1] == pytest.approx(10.0)
    ad = accumulation_distribution(
        pd.DataFrame(
            {"high": [10, 11], "low": [8, 9], "close": [9, 11], "volume": [100, 100]}
        )
    )
    assert ad.iloc[-1] != ad.iloc[0]


def test_trend_systems() -> None:
    frame = ohlcv()
    st = supertrend(frame)
    assert set(st["direction"].dropna().unique()) <= {-1, 1}
    assert np.isfinite(st["supertrend"].dropna().iloc[-1])
    sar = parabolic_sar(frame).dropna()
    assert len(sar) and np.isfinite(sar.iloc[-1])
    cloud = ichimoku(frame)
    assert {"tenkan", "kijun", "senkou_a", "senkou_b", "chikou"} <= set(cloud.columns)
    assert cloud["chikou"].iloc[-1] == pytest.approx(frame["close"].iloc[-27])


def test_levels_and_statistics() -> None:
    fib = fibonacci_retracement(100, 200)
    assert fib["0"] == 200
    assert fib["100"] == 100
    assert fib["50"] == 150
    ext = fibonacci_extension(100, 200, 150)
    assert ext["161.8"] == pytest.approx(150 + 1.618 * 100)
    pivots = pivot_points(110, 90, 105)
    assert pivots["pivot"] == pytest.approx((110 + 90 + 105) / 3)
    assert pivots["r1"] == pytest.approx(2 * pivots["pivot"] - 90)
    vol = historical_volatility(ohlcv()["close"], 20).dropna()
    assert (vol > 0).all()
    returns = ohlcv()["close"].pct_change()
    same = beta_alpha(returns, returns)
    assert same["beta"] == pytest.approx(1.0)
    assert same["correlation"] == pytest.approx(1.0)


def test_risk_metrics() -> None:
    returns = pd.Series(np.random.default_rng(3).normal(0.0005, 0.01, 200))
    assert sharpe_ratio(returns) is not None
    assert sortino_ratio(returns) is not None
    assert max_drawdown(pd.Series([100, 120, 90, 110])) == pytest.approx(25.0)
    var = value_at_risk(returns)
    cvar = conditional_value_at_risk(returns)
    assert var is not None and cvar is not None and var <= cvar
    kelly = kelly_criterion(0.6, 2.0)
    assert kelly["kelly"] == pytest.approx(0.4)
    assert kelly["half_kelly"] == pytest.approx(0.2)
    sizing = atr_position_size(
        equity=100_000, risk_pct=1, atr_value=10, atr_multiplier=2, point_value=1
    )
    assert sizing["quantity"] == 50
    assert sizing["estimated_max_loss"] == pytest.approx(1000.0)
    heat = portfolio_heat([{"max_loss": 500}, {"max_loss": 300}], 100_000)
    assert heat["heat_pct"] == pytest.approx(0.8)


def test_monte_carlo_is_seeded_and_ordered() -> None:
    returns = pd.Series(np.random.default_rng(5).normal(0, 0.01, 250))
    first = monte_carlo_risk(returns, simulations=500, horizon=20, seed=42)
    second = monte_carlo_risk(returns, simulations=500, horizon=20, seed=42)
    assert first == second
    percentiles = first["terminal_return_pct_percentiles"]
    ordered = [percentiles[key] for key in ("p1", "p5", "p25", "p50", "p75", "p95", "p99")]
    assert ordered == sorted(ordered)
    assert 0 <= first["probability_of_loss"] <= 1
