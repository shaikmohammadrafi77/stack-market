"""Market dependency: relative strength, correlation and alignment vs NIFTY 50.

Correlation is descriptive, never causal. The module returns `available: false`
when the benchmark data is missing instead of inventing values.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import log_returns, rolling_correlation, volume_sma
from app.services.analysis.structure import quick_bias
from app.services.analysis.timeframes import validate_ohlcv

BENCHMARK_TICKER = "^NSEI"
BENCHMARK_NAME = "NIFTY 50"

TIMEFRAME_SETTINGS: dict[str, dict[str, int]] = {
    "30M": {"correlation_window": 60, "relative_lookback": 50},
    "15M": {"correlation_window": 120, "relative_lookback": 50},
}


def _correlation_strength(value: float | None) -> str:
    if value is None:
        return "unavailable"
    magnitude = abs(value)
    if magnitude >= 0.7:
        return "strong"
    if magnitude >= 0.4:
        return "moderate"
    return "weak"


def _relative_label(value: float | None) -> str:
    if value is None:
        return "unknown"
    if value > 1.0:
        return "outperforming"
    if value < -1.0:
        return "underperforming"
    return "inline"


def analyze_timeframe_dependency(
    stock: pd.DataFrame,
    benchmark: pd.DataFrame,
    *,
    timeframe: str,
    sector: pd.DataFrame | None = None,
) -> dict[str, Any]:
    settings = TIMEFRAME_SETTINGS[timeframe]
    stock_frame = validate_ohlcv(stock)
    bench_frame = validate_ohlcv(benchmark)

    aligned = stock_frame[["timestamp", "close", "volume"]].merge(
        bench_frame[["timestamp", "close"]],
        on="timestamp",
        how="inner",
        suffixes=("_stock", "_bench"),
    )
    if len(aligned) < 20:
        return {
            "timeframe": timeframe,
            "available": False,
            "reason": f"Only {len(aligned)} aligned bars with {BENCHMARK_NAME}; need at least 20.",
        }

    stock_returns = log_returns(aligned["close_stock"])
    bench_returns = log_returns(aligned["close_bench"])
    window = min(settings["correlation_window"], len(aligned) - 1)
    correlation = rolling_correlation(stock_returns, bench_returns, window).iloc[-1]
    correlation_value = float(correlation) if pd.notna(correlation) else None

    covariance = float(stock_returns.cov(bench_returns))
    variance = float(bench_returns.var())
    beta = covariance / variance if variance and math.isfinite(variance) else None

    lookback = min(settings["relative_lookback"], len(aligned) - 1)
    stock_return = (
        float(aligned["close_stock"].iloc[-1] / aligned["close_stock"].iloc[-1 - lookback] - 1)
        if lookback > 0
        else None
    )
    bench_return = (
        float(aligned["close_bench"].iloc[-1] / aligned["close_bench"].iloc[-1 - lookback] - 1)
        if lookback > 0
        else None
    )
    relative_strength = (
        (stock_return - bench_return) * 100.0
        if stock_return is not None and bench_return is not None
        else None
    )

    vol_avg = volume_sma(aligned["volume"], 20)
    vol_ratio = (
        float(aligned["volume"].iloc[-1] / vol_avg.iloc[-1])
        if pd.notna(vol_avg.iloc[-1]) and vol_avg.iloc[-1] > 0
        else None
    )
    price_change = (
        float(aligned["close_stock"].iloc[-1] / aligned["close_stock"].iloc[-6] - 1)
        if len(aligned) >= 6
        else 0.0
    )
    volume_change = (
        float(aligned["volume"].iloc[-5:].mean() / aligned["volume"].iloc[-20:].mean() - 1)
        if len(aligned) >= 20 and aligned["volume"].iloc[-20:].mean() > 0
        else 0.0
    )
    divergence = None
    if price_change > 0 and volume_change < -0.1:
        divergence = "price_up_volume_down"
    elif price_change < 0 and volume_change > 0.1:
        divergence = "price_down_volume_up"

    stock_bias = quick_bias(stock_frame)
    bench_bias = quick_bias(bench_frame)
    aligned_trend = stock_bias["label"] == bench_bias["label"] and stock_bias["label"] != "neutral"

    sector_result = None
    if sector is not None and len(sector) > 0:
        sector_frame = validate_ohlcv(sector)
        sector_aligned = stock_frame[["timestamp", "close"]].merge(
            sector_frame[["timestamp", "close"]],
            on="timestamp",
            how="inner",
            suffixes=("_stock", "_sector"),
        )
        if len(sector_aligned) >= 20:
            sector_lookback = min(settings["relative_lookback"], len(sector_aligned) - 1)
            sector_returns = log_returns(sector_aligned["close_sector"])
            sector_stock_returns = log_returns(sector_aligned["close_stock"])
            sector_corr = rolling_correlation(
                sector_stock_returns, sector_returns, min(settings["correlation_window"], len(sector_aligned) - 1)
            ).iloc[-1]
            sector_relative = float(
                sector_aligned["close_stock"].iloc[-1]
                / sector_aligned["close_stock"].iloc[-1 - sector_lookback]
                - sector_aligned["close_sector"].iloc[-1]
                / sector_aligned["close_sector"].iloc[-1 - sector_lookback]
            ) * 100.0
            sector_result = {
                "relative_strength_pct": round(sector_relative, 4),
                "label": _relative_label(sector_relative),
                "correlation": None if pd.isna(sector_corr) else round(float(sector_corr), 4),
                "bars_aligned": len(sector_aligned),
            }

    return {
        "timeframe": timeframe,
        "available": True,
        "benchmark": BENCHMARK_NAME,
        "bars_aligned": len(aligned),
        "correlation": None if correlation_value is None else round(correlation_value, 4),
        "correlation_strength": _correlation_strength(correlation_value),
        "beta": None if beta is None else round(float(beta), 4),
        "relative_strength_pct": (
            None if relative_strength is None else round(float(relative_strength), 4)
        ),
        "relative_label": _relative_label(relative_strength),
        "lookback_bars": lookback,
        "stock_return_pct": None if stock_return is None else round(stock_return * 100, 4),
        "benchmark_return_pct": None if bench_return is None else round(bench_return * 100, 4),
        "volume_ratio": None if vol_ratio is None else round(vol_ratio, 4),
        "volume_expanding": bool(vol_ratio is not None and vol_ratio >= 1.5),
        "price_volume_divergence": divergence,
        "stock_bias": stock_bias["label"],
        "benchmark_bias": bench_bias["label"],
        "trend_aligned": bool(aligned_trend),
        "sector": sector_result,
        "note": "Correlation describes co-movement, not causation; it can change by regime.",
    }


def analyze_dependency(
    *,
    stock_30m: pd.DataFrame,
    stock_15m: pd.DataFrame,
    benchmark_30m: pd.DataFrame,
    benchmark_15m: pd.DataFrame,
    sector_30m: pd.DataFrame | None = None,
    sector_name: str | None = None,
    breadth: dict[str, Any] | None = None,
) -> dict[str, Any]:
    per_timeframe = {
        "30M": analyze_timeframe_dependency(
            stock_30m, benchmark_30m, timeframe="30M", sector=sector_30m
        ),
        "15M": analyze_timeframe_dependency(stock_15m, benchmark_15m, timeframe="15M"),
    }
    available = [item for item in per_timeframe.values() if item.get("available")]
    if not available:
        return {
            "timeframes": per_timeframe,
            "overall": {
                "available": False,
                "reason": "Benchmark alignment is unavailable for both 30m and 15m.",
            },
            "breadth": breadth,
            "sector_name": sector_name,
            "note": "Correlation describes co-movement, not causation.",
        }

    rs_values = [float(item["relative_strength_pct"]) for item in available if item.get("relative_strength_pct") is not None]
    rs_average = float(np.mean(rs_values)) if rs_values else None
    corr_values = [float(item["correlation"]) for item in available if item.get("correlation") is not None]
    corr_average = float(np.mean(corr_values)) if corr_values else None
    aligned_count = sum(1 for item in available if item.get("trend_aligned"))

    if rs_average is None:
        overall_label = "unknown"
    elif rs_average > 1.0:
        overall_label = "outperforming"
    elif rs_average < -1.0:
        overall_label = "underperforming"
    else:
        overall_label = "inline"

    if rs_average is not None and rs_average > 1.0 and aligned_count >= 1:
        interpretation = "Stock is showing relative strength while moving with the benchmark."
    elif rs_average is not None and rs_average < -1.0:
        interpretation = "Stock is lagging the benchmark; long setups need extra confirmation."
    else:
        interpretation = "No decisive relative-strength edge versus the benchmark."

    return {
        "timeframes": per_timeframe,
        "overall": {
            "available": True,
            "relative_strength_pct": None if rs_average is None else round(rs_average, 4),
            "relative_label": overall_label,
            "average_correlation": None if corr_average is None else round(corr_average, 4),
            "correlation_strength": _correlation_strength(corr_average),
            "trend_aligned_timeframes": aligned_count,
            "interpretation": interpretation,
        },
        "breadth": breadth,
        "sector_name": sector_name,
        "note": "Correlation describes co-movement, not causation; it can change by regime.",
    }
