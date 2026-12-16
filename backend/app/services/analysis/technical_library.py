"""Tested technical-indicator, risk-metric and simulation library.

Only pure, deterministic calculations live here. Every function either returns
a real computed value or NaN/None for insufficient history - never a filled-in
guess. Functions are not automatically wired into every live signal; the
catalog (docs/TRADING_SYSTEM_CATALOG.md) records what is used where.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd


def _series(values: pd.Series | list[float]) -> pd.Series:
    if isinstance(values, pd.Series):
        return pd.to_numeric(values, errors="coerce").astype("float64")
    return pd.to_numeric(pd.Series(values), errors="coerce").astype("float64")


def _last(series: pd.Series) -> float | None:
    clean = series.dropna()
    if clean.empty:
        return None
    value = float(clean.iloc[-1])
    return value if math.isfinite(value) else None


# ---------------------------------------------------------------------------
# Moving averages and channels
# ---------------------------------------------------------------------------
def wma(values: pd.Series, window: int) -> pd.Series:
    if window <= 0:
        raise ValueError("window must be positive")
    weights = np.arange(1, window + 1, dtype=float)
    return _series(values).rolling(window, min_periods=window).apply(
        lambda w: float(np.dot(w, weights) / weights.sum()), raw=True
    )


def hma(values: pd.Series, window: int) -> pd.Series:
    if window <= 0:
        raise ValueError("window must be positive")
    half = max(1, window // 2)
    root = max(1, int(round(math.sqrt(window))))
    raw = 2 * wma(values, half) - wma(values, window)
    return wma(raw, root)


def donchian_channels(df: pd.DataFrame, window: int = 20) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "upper": df["high"].rolling(window, min_periods=window).max(),
            "lower": df["low"].rolling(window, min_periods=window).min(),
            "middle": (
                df["high"].rolling(window, min_periods=window).max()
                + df["low"].rolling(window, min_periods=window).min()
            )
            / 2.0,
        }
    )


def keltner_channels(
    df: pd.DataFrame, window: int = 20, atr_window: int = 10, multiplier: float = 2.0
) -> pd.DataFrame:
    middle = df["close"].ewm(span=window, adjust=False, min_periods=window).mean()
    prev = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1
    ).max(axis=1)
    atr_value = tr.ewm(alpha=1 / atr_window, adjust=False, min_periods=atr_window).mean()
    return pd.DataFrame(
        {
            "middle": middle,
            "upper": middle + multiplier * atr_value,
            "lower": middle - multiplier * atr_value,
        }
    )


# ---------------------------------------------------------------------------
# Oscillators
# ---------------------------------------------------------------------------
def stochastic(df: pd.DataFrame, k_window: int = 14, d_window: int = 3) -> pd.DataFrame:
    lowest = df["low"].rolling(k_window, min_periods=k_window).min()
    highest = df["high"].rolling(k_window, min_periods=k_window).max()
    k = 100 * (df["close"] - lowest) / (highest - lowest).replace(0, np.nan)
    return pd.DataFrame({"k": k, "d": k.rolling(d_window, min_periods=d_window).mean()})


def stochastic_rsi(close: pd.Series, rsi_window: int = 14, stoch_window: int = 14) -> pd.DataFrame:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / rsi_window, adjust=False, min_periods=rsi_window).mean()
    loss = (-delta).clip(lower=0).ewm(alpha=1 / rsi_window, adjust=False, min_periods=rsi_window).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi_value = (100 - 100 / (1 + rs)).mask((loss == 0) & (gain > 0), 100).mask(
        (loss == 0) & (gain == 0), 50
    )
    lowest = rsi_value.rolling(stoch_window, min_periods=stoch_window).min()
    highest = rsi_value.rolling(stoch_window, min_periods=stoch_window).max()
    stoch = 100 * (rsi_value - lowest) / (highest - lowest).replace(0, np.nan)
    return pd.DataFrame({"rsi": rsi_value, "k": stoch, "d": stoch.rolling(3).mean()})


def cci(df: pd.DataFrame, window: int = 20) -> pd.Series:
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    mean = typical.rolling(window, min_periods=window).mean()
    deviation = typical.rolling(window, min_periods=window).apply(
        lambda values: float(np.mean(np.abs(values - np.mean(values)))), raw=True
    )
    return (typical - mean) / (0.015 * deviation.replace(0, np.nan))


def williams_r(df: pd.DataFrame, window: int = 14) -> pd.Series:
    highest = df["high"].rolling(window, min_periods=window).max()
    lowest = df["low"].rolling(window, min_periods=window).min()
    return -100 * (highest - df["close"]) / (highest - lowest).replace(0, np.nan)


def money_flow_index(df: pd.DataFrame, window: int = 14) -> pd.Series:
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    flow = typical * df["volume"]
    direction = np.sign(typical.diff()).fillna(0)
    positive = flow.where(direction > 0, 0.0).rolling(window, min_periods=window).sum()
    negative = flow.where(direction < 0, 0.0).rolling(window, min_periods=window).sum()
    ratio = positive / negative.replace(0, np.nan)
    return (100 - 100 / (1 + ratio)).mask((negative == 0) & (positive > 0), 100).mask(
        (negative == 0) & (positive == 0), 50
    )


# ---------------------------------------------------------------------------
# Volume
# ---------------------------------------------------------------------------
def accumulation_distribution(df: pd.DataFrame) -> pd.Series:
    span = (df["high"] - df["low"]).replace(0, np.nan)
    multiplier = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / span
    return (multiplier.fillna(0.0) * df["volume"]).cumsum()


def chaikin_money_flow(df: pd.DataFrame, window: int = 20) -> pd.Series:
    span = (df["high"] - df["low"]).replace(0, np.nan)
    multiplier = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / span
    flow_volume = multiplier.fillna(0.0) * df["volume"]
    return flow_volume.rolling(window, min_periods=window).sum() / df[
        "volume"
    ].rolling(window, min_periods=window).sum().replace(0, np.nan)


def rate_of_change(close: pd.Series, window: int = 10) -> pd.Series:
    return (close / close.shift(window) - 1) * 100


def momentum(close: pd.Series, window: int = 10) -> pd.Series:
    return close - close.shift(window)


def relative_volume(df: pd.DataFrame, window: int = 20) -> pd.Series:
    average = df["volume"].rolling(window, min_periods=window).mean()
    return df["volume"] / average.replace(0, np.nan)


def volume_oscillator(df: pd.DataFrame, short: int = 5, long: int = 20) -> pd.Series:
    short_avg = df["volume"].rolling(short, min_periods=short).mean()
    long_avg = df["volume"].rolling(long, min_periods=long).mean()
    return (short_avg - long_avg) / long_avg.replace(0, np.nan) * 100


# ---------------------------------------------------------------------------
# Trend systems
# ---------------------------------------------------------------------------
def supertrend(
    df: pd.DataFrame, window: int = 10, multiplier: float = 3.0
) -> pd.DataFrame:
    high, low, close = df["high"], df["low"], df["close"]
    prev = close.shift(1)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    atr_value = tr.ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    midpoint = (high + low) / 2.0
    upper = midpoint + multiplier * atr_value
    lower = midpoint - multiplier * atr_value

    upper_array = upper.to_numpy(dtype=float)
    lower_array = lower.to_numpy(dtype=float)
    close_array = close.to_numpy(dtype=float)
    n = len(df)
    final_upper = np.full(n, np.nan)
    final_lower = np.full(n, np.nan)
    direction = np.ones(n, dtype=int)
    for index in range(n):
        if index == 0 or not np.isfinite(final_upper[index - 1]):
            final_upper[index] = upper_array[index]
            final_lower[index] = lower_array[index]
        else:
            final_upper[index] = (
                upper_array[index]
                if upper_array[index] < final_upper[index - 1]
                or close_array[index - 1] > final_upper[index - 1]
                else final_upper[index - 1]
            )
            final_lower[index] = (
                lower_array[index]
                if lower_array[index] > final_lower[index - 1]
                or close_array[index - 1] < final_lower[index - 1]
                else final_lower[index - 1]
            )
        direction[index] = (
            -1
            if np.isfinite(final_upper[index]) and close_array[index] < final_upper[index]
            else 1
        )
    line = np.where(direction == 1, final_lower, final_upper)
    return pd.DataFrame(
        {
            "supertrend": line,
            "direction": direction,
            "upper": final_upper,
            "lower": final_lower,
        },
        index=df.index,
    )


def parabolic_sar(
    df: pd.DataFrame, step: float = 0.02, maximum: float = 0.2
) -> pd.Series:
    high, low = df["high"].to_numpy(dtype=float), df["low"].to_numpy(dtype=float)
    n = len(df)
    sar = np.full(n, np.nan)
    if n < 2:
        return pd.Series(sar, index=df.index)
    bullish = True
    af = step
    sar[0] = low[0]
    extreme = high[0]
    for index in range(1, n):
        previous = sar[index - 1]
        candidate = previous + af * (extreme - previous)
        if bullish:
            candidate = min(candidate, low[index - 1])
            if low[index] < candidate:
                bullish = False
                candidate = extreme
                extreme = low[index]
                af = step
            elif high[index] > extreme:
                extreme = high[index]
                af = min(maximum, af + step)
        else:
            candidate = max(candidate, high[index - 1])
            if high[index] > candidate:
                bullish = True
                candidate = extreme
                extreme = high[index]
                af = step
            elif low[index] < extreme:
                extreme = low[index]
                af = min(maximum, af + step)
        sar[index] = candidate
    return pd.Series(sar, index=df.index)


def ichimoku(
    df: pd.DataFrame,
    tenkan: int = 9,
    kijun: int = 26,
    senkou: int = 52,
) -> pd.DataFrame:
    conversion = (df["high"].rolling(tenkan).max() + df["low"].rolling(tenkan).min()) / 2
    base = (df["high"].rolling(kijun).max() + df["low"].rolling(kijun).min()) / 2
    span_a = ((conversion + base) / 2).shift(kijun)
    span_b = (
        (df["high"].rolling(senkou).max() + df["low"].rolling(senkou).min()) / 2
    ).shift(kijun)
    return pd.DataFrame(
        {
            "tenkan": conversion,
            "kijun": base,
            "senkou_a": span_a,
            "senkou_b": span_b,
            # Chikou is plotted at its lagged position; no future close is used.
            "chikou": df["close"].shift(kijun),
        }
    )


# ---------------------------------------------------------------------------
# Levels and statistics
# ---------------------------------------------------------------------------
def fibonacci_retracement(low: float, high: float) -> dict[str, float]:
    if high < low:
        low, high = high, low
    span = high - low
    return {
        "0": high,
        "23.6": high - 0.236 * span,
        "38.2": high - 0.382 * span,
        "50": high - 0.5 * span,
        "61.8": high - 0.618 * span,
        "78.6": high - 0.786 * span,
        "100": low,
    }


def fibonacci_extension(low: float, high: float, anchor: float) -> dict[str, float]:
    span = high - low
    return {
        "127.2": anchor + 1.272 * span,
        "161.8": anchor + 1.618 * span,
        "200": anchor + 2.0 * span,
    }


def pivot_points(high: float, low: float, close: float) -> dict[str, float]:
    pivot = (high + low + close) / 3.0
    return {
        "pivot": pivot,
        "r1": 2 * pivot - low,
        "r2": pivot + (high - low),
        "r3": high + 2 * (pivot - low),
        "s1": 2 * pivot - high,
        "s2": pivot - (high - low),
        "s3": low - 2 * (high - pivot),
    }


def historical_volatility(close: pd.Series, window: int = 20, periods_per_year: float = 252) -> pd.Series:
    returns = np.log(close / close.shift(1))
    return returns.rolling(window, min_periods=window).std(ddof=1) * math.sqrt(periods_per_year)


def beta_alpha(asset: pd.Series, benchmark: pd.Series, periods_per_year: float = 252) -> dict[str, float | None]:
    aligned = pd.concat([asset, benchmark], axis=1).dropna()
    if len(aligned) < 3:
        return {"beta": None, "alpha_annualized": None, "correlation": None}
    a = aligned.iloc[:, 0].to_numpy(dtype=float)
    b = aligned.iloc[:, 1].to_numpy(dtype=float)
    variance = float(np.var(b, ddof=1))
    if variance <= 0:
        return {"beta": None, "alpha_annualized": None, "correlation": None}
    beta = float(np.cov(a, b, ddof=1)[0, 1] / variance)
    alpha = (float(np.mean(a)) - beta * float(np.mean(b))) * periods_per_year
    correlation = float(np.corrcoef(a, b)[0, 1])
    return {"beta": round(beta, 6), "alpha_annualized": round(alpha, 6), "correlation": round(correlation, 6)}


# ---------------------------------------------------------------------------
# Risk metrics
# ---------------------------------------------------------------------------
def sharpe_ratio(returns: pd.Series, risk_free: float = 0.0, periods_per_year: float = 252) -> float | None:
    clean = returns.dropna()
    if len(clean) < 2:
        return None
    excess = clean - risk_free / periods_per_year
    deviation = float(excess.std(ddof=1))
    if deviation <= 0:
        return None
    return round(float(excess.mean()) / deviation * math.sqrt(periods_per_year), 6)


def sortino_ratio(returns: pd.Series, risk_free: float = 0.0, periods_per_year: float = 252) -> float | None:
    clean = returns.dropna()
    if len(clean) < 2:
        return None
    excess = clean - risk_free / periods_per_year
    downside = excess[excess < 0]
    if len(downside) < 2:
        return None
    deviation = float(downside.std(ddof=1))
    if deviation <= 0:
        return None
    return round(float(excess.mean()) / deviation * math.sqrt(periods_per_year), 6)


def max_drawdown(equity: pd.Series) -> float:
    values = equity.dropna().astype(float)
    if values.empty:
        return 0.0
    drawdown = values / values.cummax() - 1.0
    return round(float(-drawdown.min()) * 100.0, 6)


def value_at_risk(returns: pd.Series, confidence: float = 0.95) -> float | None:
    clean = returns.dropna()
    if len(clean) < 20:
        return None
    quantile = float(np.quantile(clean, 1 - confidence))
    return round(-quantile * 100, 6)


def conditional_value_at_risk(returns: pd.Series, confidence: float = 0.95) -> float | None:
    clean = returns.dropna()
    if len(clean) < 20:
        return None
    quantile = float(np.quantile(clean, 1 - confidence))
    tail = clean[clean <= quantile]
    if tail.empty:
        return None
    return round(-float(tail.mean()) * 100, 6)


def kelly_criterion(win_rate: float, payoff_ratio: float) -> dict[str, float | None]:
    if not 0 <= win_rate <= 1 or payoff_ratio <= 0:
        return {"kelly": None, "half_kelly": None, "quarter_kelly": None}
    kelly = win_rate - (1 - win_rate) / payoff_ratio
    return {
        "kelly": round(kelly, 6),
        "half_kelly": round(max(0.0, kelly) / 2, 6),
        "quarter_kelly": round(max(0.0, kelly) / 4, 6),
    }


def atr_position_size(
    *, equity: float, risk_pct: float, atr_value: float, atr_multiplier: float, point_value: float = 1.0
) -> dict[str, Any]:
    if equity <= 0 or risk_pct <= 0 or atr_value <= 0 or atr_multiplier <= 0 or point_value <= 0:
        return {"available": False, "reason": "All inputs must be positive."}
    risk_amount = equity * risk_pct / 100.0
    risk_per_unit = atr_value * atr_multiplier * point_value
    quantity = int(math.floor(risk_amount / risk_per_unit))
    return {
        "available": quantity > 0,
        "risk_amount": round(risk_amount, 2),
        "risk_per_unit": round(risk_per_unit, 4),
        "quantity": quantity,
        "estimated_max_loss": round(quantity * risk_per_unit, 2),
        "formula": "floor(equity x risk% / (ATR x multiplier x point_value))",
    }


def portfolio_heat(open_positions: list[dict[str, Any]], equity: float) -> dict[str, Any]:
    if equity <= 0:
        return {"available": False, "reason": "Equity must be positive."}
    total = sum(abs(float(item.get("max_loss") or 0.0)) for item in open_positions)
    return {
        "available": True,
        "open_positions": len(open_positions),
        "heat_amount": round(total, 2),
        "heat_pct": round(total / equity * 100, 4),
        "note": "Heat is total open risk, not expected return.",
    }


def monte_carlo_risk(
    returns: pd.Series,
    *,
    simulations: int = 2000,
    horizon: int = 20,
    seed: int = 7,
) -> dict[str, Any]:
    clean = returns.dropna().to_numpy(dtype=float)
    if len(clean) < 30 or simulations <= 0 or horizon <= 0:
        return {"available": False, "reason": "Need at least 30 returns and positive settings."}
    rng = np.random.default_rng(seed)
    draws = rng.choice(clean, size=(simulations, horizon), replace=True)
    terminal = np.prod(1.0 + draws, axis=1) - 1.0
    percentiles = {
        f"p{int(p * 100)}": round(float(np.quantile(terminal, p)) * 100, 4)
        for p in (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)
    }
    return {
        "available": True,
        "simulations": simulations,
        "horizon_bars": horizon,
        "seed": seed,
        "terminal_return_pct_percentiles": percentiles,
        "probability_of_loss": round(float((terminal < 0).mean()), 4),
        "worst_terminal_return_pct": round(float(terminal.min()) * 100, 4),
        "best_terminal_return_pct": round(float(terminal.max()) * 100, 4),
        "note": "Bootstrapped from the sample; it does not predict the future.",
    }
