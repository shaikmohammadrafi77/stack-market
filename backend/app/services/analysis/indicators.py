"""Deterministic technical indicators (pandas/numpy only).

All functions are pure and preserve the input index. Warm-up periods return NaN;
callers must treat NaN as "insufficient history", never as zero.
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np
import pandas as pd

DEFAULT_RSI_PERIOD: Final[int] = 14
DEFAULT_ATR_PERIOD: Final[int] = 14
DEFAULT_ADX_PERIOD: Final[int] = 14


def _series(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").astype("float64")


def sma(values: pd.Series, window: int) -> pd.Series:
    if window <= 0:
        raise ValueError("window must be positive")
    return _series(values).rolling(window=window, min_periods=window).mean()


def ema(values: pd.Series, span: int) -> pd.Series:
    if span <= 0:
        raise ValueError("span must be positive")
    return _series(values).ewm(span=span, adjust=False, min_periods=span).mean()


def wilder(values: pd.Series, period: int) -> pd.Series:
    if period <= 0:
        raise ValueError("period must be positive")
    return _series(values).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def rsi(close: pd.Series, period: int = DEFAULT_RSI_PERIOD) -> pd.Series:
    close = _series(close)
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = wilder(gain, period)
    avg_loss = wilder(loss, period)

    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    result = 100.0 - (100.0 / (1.0 + rs))
    both_flat = (avg_gain == 0.0) & (avg_loss == 0.0)
    only_gains = (avg_loss == 0.0) & (avg_gain > 0.0)
    result = result.mask(both_flat, 50.0).mask(only_gains, 100.0)
    return result


def macd(
    close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> pd.DataFrame:
    close = _series(close)
    fast_ema = ema(close, fast)
    slow_ema = ema(close, slow)
    line = fast_ema - slow_ema
    signal_line = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame(
        {"macd": line, "signal": signal_line, "histogram": line - signal_line},
        index=close.index,
    )


def true_range(df: pd.DataFrame) -> pd.Series:
    high = _series(df["high"])
    low = _series(df["low"])
    close = _series(df["close"])
    previous = close.shift(1)
    ranges = pd.concat(
        [(high - low), (high - previous).abs(), (low - previous).abs()], axis=1
    )
    return ranges.max(axis=1)


def atr(df: pd.DataFrame, period: int = DEFAULT_ATR_PERIOD) -> pd.Series:
    return wilder(true_range(df), period)


def directional_movement(df: pd.DataFrame, period: int = DEFAULT_ADX_PERIOD) -> pd.DataFrame:
    high = _series(df["high"])
    low = _series(df["low"])
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index
    )
    tr = true_range(df)
    smoothed_tr = wilder(tr, period)
    plus_di = 100.0 * wilder(plus_dm, period) / smoothed_tr.replace(0.0, np.nan)
    minus_di = 100.0 * wilder(minus_dm, period) / smoothed_tr.replace(0.0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    adx = wilder(dx, period)
    return pd.DataFrame({"adx": adx, "plus_di": plus_di, "minus_di": minus_di}, index=df.index)


def volume_sma(volume: pd.Series, window: int = 20) -> pd.Series:
    return sma(volume, window)


def log_returns(close: pd.Series) -> pd.Series:
    close = _series(close)
    return np.log(close / close.shift(1)).replace([np.inf, -np.inf], np.nan)


def pct_change(close: pd.Series) -> pd.Series:
    return _series(close).pct_change().replace([np.inf, -np.inf], np.nan)


def slope(values: pd.Series, window: int = 5) -> pd.Series:
    """Rolling least-squares slope per bar (price units per bar)."""
    values = _series(values)
    if window < 2:
        raise ValueError("window must be >= 2")
    x = np.arange(window, dtype=float)
    x_centered = x - x.mean()
    denominator = float((x_centered**2).sum())

    def _calc(window_values: np.ndarray) -> float:
        if np.isnan(window_values).any():
            return float("nan")
        y_centered = window_values - window_values.mean()
        return float((x_centered * y_centered).sum() / denominator)

    return values.rolling(window=window, min_periods=window).apply(_calc, raw=True)


def rolling_correlation(left: pd.Series, right: pd.Series, window: int) -> pd.Series:
    left = _series(left)
    right = _series(right)
    return left.rolling(window=window, min_periods=window).corr(right)


def annualized_volatility(returns: pd.Series, periods_per_year: float) -> float | None:
    clean = _series(returns).dropna()
    if len(clean) < 2:
        return None
    value = float(clean.std(ddof=1)) * math.sqrt(periods_per_year)
    return value if math.isfinite(value) else None


def last_value(values: pd.Series) -> float | None:
    clean = _series(values).dropna()
    if clean.empty:
        return None
    value = float(clean.iloc[-1])
    return value if math.isfinite(value) else None


def to_float(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def rounded(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)
