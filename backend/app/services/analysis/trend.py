"""Long-term multi-timeframe regime scoring."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import (
    annualized_volatility,
    atr,
    directional_movement,
    ema,
    last_value,
    log_returns,
    macd,
    rsi,
    slope,
    sma,
    volume_sma,
)
from app.services.analysis.structure import structure_state, support_resistance, volume_trend
from app.services.analysis.timeframes import MIN_CANDLES, TIMEFRAME_LABELS

PERIODS_PER_YEAR: dict[str, float] = {
    "1Y": 1.0,
    "1MO": 12.0,
    "1W": 52.0,
    "1D": 252.0,
    "1H": 6.25 * 252,
    "30M": 12.5 * 252,
    "15M": 25 * 252,
    "5M": 75 * 252,
    "1MIN": 375 * 252,
}

REGIME_STRONG_BULL = "strong_bullish"
REGIME_WEAK_BULL = "weak_bullish"
REGIME_SIDEWAYS = "sideways"
REGIME_WEAK_BEAR = "weak_bearish"
REGIME_STRONG_BEAR = "strong_bearish"


def score_to_regime(score: float) -> str:
    if score >= 60:
        return REGIME_STRONG_BULL
    if score >= 20:
        return REGIME_WEAK_BULL
    if score > -20:
        return REGIME_SIDEWAYS
    if score > -60:
        return REGIME_WEAK_BEAR
    return REGIME_STRONG_BEAR


def _last(series: pd.Series) -> float | None:
    value = last_value(series)
    return None if value is None else round(float(value), 4)


def analyze_timeframe(
    key: str,
    df: pd.DataFrame,
    *,
    source: str | None = None,
) -> dict[str, Any]:
    minimum = MIN_CANDLES[key]
    label = TIMEFRAME_LABELS[key]
    base = {
        "key": key,
        "label": label,
        "source": source or (df.attrs.get("source") if df is not None else None),
        "rows": int(len(df)) if df is not None else 0,
        "minimum_rows": minimum,
    }
    if df is None or len(df) < minimum:
        return {
            **base,
            "status": "insufficient_data",
            "regime": None,
            "score": None,
            "reason": f"Need at least {minimum} candles; got {0 if df is None else len(df)}.",
        }

    frame = df.reset_index(drop=True)
    close = frame["close"]
    last_close = float(close.iloc[-1])
    sma50 = sma(close, 50)
    sma200 = sma(close, 200)
    ema20 = ema(close, 20)
    ema50 = ema(close, 50)
    rsi14 = rsi(close, 14)
    macd_df = macd(close)
    adx_df = directional_movement(frame)
    atr14 = atr(frame, 14)
    vol_avg = volume_sma(frame["volume"], 20)
    returns = log_returns(close)
    slope50 = slope(sma50, 5)

    components: list[dict[str, Any]] = []
    score = 0.0

    def add(rule: str, points: int, met: bool | None) -> None:
        nonlocal score
        if met is None:
            components.append({"rule": rule, "points": 0, "met": None})
            return
        applied = points if met else 0
        score += applied
        components.append({"rule": rule, "points": applied, "met": bool(met)})

    sma50_value = _last(sma50)
    sma200_value = _last(sma200)
    ema20_value = _last(ema20)
    ema50_value = _last(ema50)
    rsi_value = _last(rsi14)
    hist_value = _last(macd_df["histogram"])
    adx_value = _last(adx_df["adx"])
    plus_di = _last(adx_df["plus_di"])
    minus_di = _last(adx_df["minus_di"])
    atr_value = _last(atr14)
    slope_value = _last(slope50)

    add("close > SMA50", 15, None if sma50_value is None else last_close > sma50_value)
    add("close > SMA200", 15, None if sma200_value is None else last_close > sma200_value)
    add("EMA20 > EMA50", 10, None if ema20_value is None or ema50_value is None else ema20_value > ema50_value)
    add("SMA50 rising", 10, None if slope_value is None else slope_value > 0)

    if rsi_value is not None:
        add("RSI >= 55", 10, rsi_value >= 55)
        add("RSI <= 45", -10, rsi_value <= 45)
    else:
        add("RSI >= 55", 10, None)
        add("RSI <= 45", -10, None)

    add("MACD histogram > 0", 10, None if hist_value is None else hist_value > 0)

    if adx_value is not None and plus_di is not None and minus_di is not None:
        trending = adx_value >= 20
        add("ADX >= 20 and DI+ > DI-", 10, trending and plus_di > minus_di)
        add("ADX >= 20 and DI- > DI+", -10, trending and minus_di > plus_di)
    else:
        add("ADX >= 20 and DI+ > DI-", 10, None)
        add("ADX >= 20 and DI- > DI+", -10, None)

    structure = structure_state(frame)
    add(
        "Higher highs and higher lows",
        20,
        True if structure["trend"] == "up" else False if structure["trend"] in {"down", "contracting"} else None,
    )
    add(
        "Lower highs and lower lows",
        -20,
        True if structure["trend"] == "down" else False if structure["trend"] in {"up", "expanding"} else None,
    )

    volume = volume_trend(frame)
    price_change_5 = (
        ((last_close - float(close.iloc[-6])) / float(close.iloc[-6])) * 100.0
        if len(close) >= 6 and float(close.iloc[-6]) != 0
        else None
    )
    if price_change_5 is not None and volume["trend"] != "flat":
        add(
            "Price up with expanding volume",
            5,
            price_change_5 > 0 and volume["trend"] == "expanding",
        )
        add(
            "Price down with expanding volume",
            -5,
            price_change_5 < 0 and volume["trend"] == "expanding",
        )
        add(
            "Price up with falling volume",
            -5,
            price_change_5 > 0 and volume["trend"] == "contracting",
        )

    score = max(-100.0, min(100.0, score))
    regime = score_to_regime(score)
    volatility = annualized_volatility(returns, PERIODS_PER_YEAR[key])
    levels = support_resistance(frame)
    limited_history = sma200_value is None or sma50_value is None

    return {
        **base,
        "status": "ok",
        "regime": regime,
        "score": round(score, 2),
        "close": round(last_close, 4),
        "limited_history": bool(limited_history),
        "indicators": {
            "sma50": sma50_value,
            "sma200": sma200_value,
            "ema20": ema20_value,
            "ema50": ema50_value,
            "rsi14": None if rsi_value is None else round(rsi_value, 2),
            "macd_histogram": None if hist_value is None else round(hist_value, 4),
            "adx14": None if adx_value is None else round(adx_value, 2),
            "plus_di": None if plus_di is None else round(plus_di, 2),
            "minus_di": None if minus_di is None else round(minus_di, 2),
            "atr14": atr_value,
            "average_volume20": None if (avg := last_value(vol_avg)) is None else round(avg, 4),
            "annualized_volatility": None if volatility is None else round(volatility, 4),
        },
        "structure": structure,
        "volume": volume,
        "levels": levels["levels"],
        "components": components,
        "reason": f"{label} regime is {regime.replace('_', ' ')} (score {score:.0f}).",
    }


def analyze_long_term(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    analyses = {
        key: analyze_timeframe(key, frames.get(key)) for key in ("1Y", "1MO", "1W", "1D")
    }
    weights = {"1D": 0.40, "1W": 0.35, "1MO": 0.15, "1Y": 0.10}
    available = {
        key: analysis
        for key, analysis in analyses.items()
        if analysis.get("status") == "ok" and analysis.get("score") is not None
    }
    if not available:
        return {
            "timeframes": analyses,
            "overall": {
                "status": "insufficient_data",
                "score": None,
                "regime": None,
                "alignment": 0,
            },
        }

    total_weight = sum(weights[key] for key in available)
    weighted = sum(float(available[key]["score"]) * weights[key] for key in available) / total_weight
    regimes = [available[key]["regime"] for key in available]
    bullish = sum(1 for regime in regimes if regime in {REGIME_STRONG_BULL, REGIME_WEAK_BULL})
    bearish = sum(1 for regime in regimes if regime in {REGIME_STRONG_BEAR, REGIME_WEAK_BEAR})
    alignment = max(bullish, bearish)

    return {
        "timeframes": analyses,
        "overall": {
            "status": "ok",
            "score": round(weighted, 2),
            "regime": score_to_regime(weighted),
            "alignment": int(alignment),
            "available_timeframes": len(available),
            "bullish_timeframes": bullish,
            "bearish_timeframes": bearish,
        },
    }


def regime_bias(regime: str | None) -> int:
    if regime == REGIME_STRONG_BULL:
        return 2
    if regime == REGIME_WEAK_BULL:
        return 1
    if regime in {REGIME_STRONG_BEAR, REGIME_WEAK_BEAR}:
        return -1 if regime == REGIME_WEAK_BEAR else -2
    return 0


def safe_round(value: float | None, digits: int = 4) -> float | None:
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)
