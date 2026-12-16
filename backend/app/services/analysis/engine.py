"""Orchestration: build all nine timeframes and one decision payload."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis import decision as decision_engine
from app.services.analysis.dependency import analyze_dependency
from app.services.analysis.indicators import ema, last_value, macd, rsi
from app.services.analysis.patterns import detect_patterns, pattern_summary
from app.services.analysis.setups import identify_setups
from app.services.analysis.structure import support_resistance
from app.services.analysis.timeframes import (
    MIN_CANDLES,
    TIMEFRAME_LABELS,
    TIMEFRAME_ORDER,
    TIMEFRAME_RESPONSIBILITY,
    aggregate_minutes,
    aggregate_period,
    validate_ohlcv,
)
from app.services.analysis.trend import analyze_long_term, analyze_timeframe

DAILY_STALE_DAYS = 5.0
INTRADAY_STALE_MINUTES = 20.0
# Market closure and exchange holidays are not missing live updates. Only a
# week-old intraday dataset is treated as stale while the market is closed.
INTRADAY_CLOSED_STALE_HOURS = 24.0 * 7


def _frame_entry(
    frame: pd.DataFrame | None,
    minimum: int,
    *,
    now: datetime,
    market_open: bool,
    kind: str,
) -> dict[str, Any]:
    if frame is None or len(frame) == 0:
        return {
            "rows": 0,
            "minimum": minimum,
            "start": None,
            "end": None,
            "last_candle_timestamp": None,
            "last_data_timestamp": None,
            "age_minutes": None,
            "stale": True,
            "stale_after_minutes": None,
            "status": "missing",
            "freshness": "UNAVAILABLE",
            "reason": "No candles were provided.",
            "source": None,
            "fetched_at": None,
            "market_open": market_open,
        }

    label_timestamp = pd.Timestamp(frame["timestamp"].iloc[-1])
    if label_timestamp.tzinfo is not None:
        label_timestamp = label_timestamp.tz_convert("UTC")
    else:
        label_timestamp = label_timestamp.tz_localize("UTC")
    # Aggregated frames label a bucket with its first bar (1Y/1Mo/1W) or the
    # bucket start (1H/30m/15m). Freshness must use the last underlying
    # observation recorded by the aggregation, not that label.
    observed = frame.attrs.get("last_observed_timestamp")
    end = pd.Timestamp(observed) if observed else label_timestamp
    if end.tzinfo is None:
        end = end.tz_localize("UTC")
    else:
        end = end.tz_convert("UTC")
    reference = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    reference = reference.astimezone(UTC)
    end_dt = end.to_pydatetime()
    age_minutes = (reference - end_dt).total_seconds() / 60.0

    if kind == "daily":
        stale_after = DAILY_STALE_DAYS * 24 * 60
    elif market_open:
        stale_after = INTRADAY_STALE_MINUTES
    else:
        stale_after = INTRADAY_CLOSED_STALE_HOURS * 60

    stale = bool(age_minutes > stale_after)
    if len(frame) < minimum:
        status = "insufficient"
        freshness = "INCOMPLETE"
        reason = f"{len(frame)} candles present; {minimum} required."
    elif stale:
        status = "stale"
        freshness = "STALE"
        reason = (
            f"Data age {age_minutes:.0f} min exceeds the {stale_after:.0f} min limit "
            f"for {'daily' if kind == 'daily' else 'intraday'} data."
        )
    else:
        status = "ok"
        if kind == "daily":
            freshness = "DELAYED"
            reason = "Daily/end-of-day candle: historical data is never labelled LIVE."
        elif not market_open:
            freshness = "DELAYED"
            reason = (
                "Market closed: the last candle is the closing snapshot, not a missing "
                "live update. Exchange holidays are not treated as data failures."
            )
        elif frame.attrs.get("delayed"):
            freshness = "DELAYED"
            reason = "Provider marks this dataset as delayed."
        else:
            freshness = "LIVE"
            reason = None

    return {
        "rows": int(len(frame)),
        "minimum": int(minimum),
        "start": pd.Timestamp(frame["timestamp"].iloc[0]).isoformat(),
        "end": label_timestamp.isoformat(),
        "last_candle_timestamp": label_timestamp.isoformat(),
        "last_data_timestamp": end.isoformat(),
        "label_method": frame.attrs.get("label_method"),
        "age_minutes": round(age_minutes, 2),
        "stale": bool(stale),
        "stale_after_minutes": stale_after,
        "status": status,
        "freshness": freshness,
        "reason": reason,
        "source": frame.attrs.get("source"),
        "fetched_at": frame.attrs.get("fetched_at"),
        "market_open": market_open,
    }


def data_quality_report(
    frames: dict[str, pd.DataFrame],
    *,
    now: datetime,
    market_open: bool,
    benchmark_frames: dict[str, pd.DataFrame] | None = None,
    require_benchmark: bool = True,
    benchmark_ticker: str | None = None,
    benchmark_note: str | None = None,
    data_errors: dict[str, str] | None = None,
) -> dict[str, Any]:
    issues: list[str] = []
    entries: dict[str, Any] = {}

    for key in TIMEFRAME_ORDER:
        frame = frames.get(key)
        kind = "daily" if key in {"1Y", "1MO", "1W", "1D"} else "intraday"
        entry = _frame_entry(
            frame, MIN_CANDLES[key], now=now, market_open=market_open, kind=kind
        )
        entries[key] = entry
        if entry["status"] == "missing":
            issues.append(f"{TIMEFRAME_LABELS[key]} data is missing.")
        elif entry["status"] == "insufficient":
            issues.append(
                f"{TIMEFRAME_LABELS[key]} has {entry['rows']} candles; "
                f"{MIN_CANDLES[key]} required."
            )
        elif entry["status"] == "stale":
            issues.append(f"{TIMEFRAME_LABELS[key]} data is stale (age {entry['age_minutes']:.0f} min).")

    if require_benchmark:
        benchmark_name = benchmark_ticker or "^NSEI"
        for key in ("30M", "15M"):
            bench = (benchmark_frames or {}).get(key)
            label = TIMEFRAME_LABELS[key]
            if bench is None or len(bench) < 20:
                error = (data_errors or {}).get("benchmark_five_minute")
                detail = f": {error}" if error else "."
                issues.append(f"{benchmark_name} benchmark {label} data is unavailable{detail}")
                entries[f"benchmark_{key}"] = {
                    "rows": 0 if bench is None else int(len(bench)),
                    "status": "missing",
                    "freshness": "UNAVAILABLE",
                    "benchmark_ticker": benchmark_name,
                    "reason": error or "No benchmark candles were returned.",
                }
            else:
                entry = _frame_entry(
                    bench, 20, now=now, market_open=market_open, kind="intraday"
                )
                entry["benchmark_ticker"] = benchmark_name
                entries[f"benchmark_{key}"] = entry

    return {
        "ok": not issues,
        "market_open": market_open,
        "checked_at": now.isoformat(),
        "issues": issues,
        "timeframes": entries,
        "require_benchmark": require_benchmark,
        "benchmark_ticker": benchmark_ticker,
        "benchmark_note": benchmark_note,
        "provider_errors": data_errors or {},
    }


def _execution_view(one_minute: pd.DataFrame | None) -> dict[str, Any]:
    if one_minute is None or len(one_minute) < 15:
        return {
            "status": "insufficient_data",
            "bias": None,
            "detail": "Not enough 1m bars to assess execution momentum.",
            "rows": 0 if one_minute is None else int(len(one_minute)),
        }

    frame = one_minute.reset_index(drop=True)
    close = frame["close"]
    ema9 = last_value(ema(close, 9))
    ema21 = last_value(ema(close, 21))
    hist = last_value(macd(close)["histogram"])
    rsi_value = last_value(rsi(close, 14))
    last_close = float(close.iloc[-1])

    score = 0
    if ema9 is not None and ema21 is not None:
        score += 1 if ema9 > ema21 else -1
    if hist is not None:
        score += 1 if hist > 0 else -1
    if rsi_value is not None:
        if rsi_value >= 55:
            score += 1
        elif rsi_value <= 45:
            score -= 1
    if len(close) >= 4:
        score += 1 if last_close > float(close.iloc[-4]) else -1

    if score >= 2:
        bias = "bullish"
    elif score <= -2:
        bias = "bearish"
    else:
        bias = "neutral"

    return {
        "status": "ok",
        "bias": bias,
        "score": score,
        "rows": int(len(frame)),
        "ema9": ema9,
        "ema21": ema21,
        "macd_histogram": None if hist is None else round(hist, 4),
        "rsi14": None if rsi_value is None else round(rsi_value, 2),
        "last_close": round(last_close, 4),
        "detail": (
            f"1m EMA9 {'above' if (ema9 or 0) > (ema21 or 0) else 'below'} EMA21, "
            f"MACD histogram {hist if hist is not None else 'n/a'}, RSI {rsi_value if rsi_value is not None else 'n/a'}."
        ),
    }


def _r(x: float | None, digits: int = 4) -> float | None:
    if x is None or not np.isfinite(x):
        return None
    return round(float(x), digits)


def build_frames_from_raw(
    *,
    daily: pd.DataFrame,
    five_minute: pd.DataFrame | None,
    one_minute: pd.DataFrame | None,
) -> dict[str, pd.DataFrame]:
    """Build all nine frames, degrading gracefully when a dataset is missing."""
    frames: dict[str, pd.DataFrame] = {"1D": validate_ohlcv(daily)}
    frames["1MO"] = aggregate_period(daily, "ME")
    frames["1W"] = aggregate_period(daily, "W-FRI")
    frames["1Y"] = aggregate_period(daily, "YE")

    if five_minute is not None and len(five_minute) >= 5:
        frames["5M"] = validate_ohlcv(five_minute)
        frames["1H"] = aggregate_minutes(five_minute, 60)
        frames["30M"] = aggregate_minutes(five_minute, 30)
        frames["15M"] = aggregate_minutes(five_minute, 15)
    if one_minute is not None and len(one_minute) > 0:
        frames["1MIN"] = validate_ohlcv(one_minute)
    return frames


def build_analysis(
    ticker: str,
    *,
    frames: dict[str, pd.DataFrame],
    benchmark_frames: dict[str, pd.DataFrame] | None,
    sector_frames: dict[str, pd.DataFrame] | None = None,
    sector_name: str | None = None,
    market_open: bool = False,
    now: datetime | None = None,
    source_meta: dict[str, Any] | None = None,
    breadth: dict[str, Any] | None = None,
    min_rr: float = 1.5,
    benchmark_ticker: str | None = None,
    benchmark_note: str | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    quality = data_quality_report(
        frames,
        now=now,
        market_open=market_open,
        benchmark_frames=benchmark_frames,
        require_benchmark=True,
        benchmark_ticker=benchmark_ticker,
        benchmark_note=benchmark_note,
        data_errors=(source_meta or {}).get("errors"),
    )

    long_term = analyze_long_term(frames)
    daily_levels = (long_term.get("timeframes", {}).get("1D") or {}).get("levels") or []

    hourly_frame = frames.get("1H")
    hourly: dict[str, Any] = {
        "status": "insufficient_data",
        "patterns": [],
        "pattern_statistics": [],
        "levels": [],
    }
    if hourly_frame is not None and len(hourly_frame) >= MIN_CANDLES["1H"]:
        hourly_analysis = analyze_timeframe("1H", hourly_frame)
        hourly_levels = support_resistance(hourly_frame)
        patterns = detect_patterns(
            hourly_frame,
            support_levels=hourly_levels["supports"] + [level["price"] for level in daily_levels],
            resistance_levels=hourly_levels["resistances"] + [level["price"] for level in daily_levels],
            provisional_last=market_open,
        )
        hourly = {
            **hourly_analysis,
            "patterns": patterns,
            "pattern_statistics": pattern_summary(patterns, hourly_frame),
            "levels": hourly_levels["levels"],
            "recent_patterns": [
                pattern
                for pattern in patterns
                if pattern["index"] >= len(hourly_frame) - 10
            ],
        }

    dependency: dict[str, Any] | None = None
    required_frames = [frames.get("30M"), frames.get("15M")]
    bench_ready = bool(
        benchmark_frames
        and benchmark_frames.get("30M") is not None
        and benchmark_frames.get("15M") is not None
    )
    if all(frame is not None and len(frame) >= 20 for frame in required_frames) and bench_ready:
        dependency = analyze_dependency(
            stock_30m=frames["30M"],
            stock_15m=frames["15M"],
            benchmark_30m=benchmark_frames["30M"],
            benchmark_15m=benchmark_frames["15M"],
            sector_30m=(sector_frames or {}).get("30M"),
            sector_name=sector_name,
            breadth=breadth,
        )
    else:
        dependency = {
            "timeframes": {},
            "overall": {
                "available": False,
                "reason": "Benchmark or stock intraday data is insufficient for dependency analysis.",
            },
            "breadth": breadth,
            "sector_name": sector_name,
            "note": "Correlation describes co-movement, not causation.",
        }

    overall_regime = (long_term.get("overall") or {}).get("regime")
    if overall_regime and overall_regime.endswith("bullish"):
        higher_bias = "bullish"
    elif overall_regime and overall_regime.endswith("bearish"):
        higher_bias = "bearish"
    else:
        higher_bias = "neutral"

    setups: dict[str, Any]
    if frames.get("5M") is not None:
        setups = identify_setups(
            frames["5M"],
            higher_timeframe_bias=higher_bias,
            min_rr=min_rr,
            bar_status="provisional" if market_open else "closed",
        )
    else:
        setups = {
            "available": False,
            "reason": "5m data is unavailable.",
            "setups": [],
            "best": None,
            "higher_timeframe_bias": higher_bias,
        }

    execution = _execution_view(frames.get("1MIN"))
    price = None
    for key in ("5M", "1D", "1H"):
        frame = frames.get(key)
        if frame is not None and len(frame) > 0:
            price = float(frame["close"].iloc[-1])
            break

    result = decision_engine.decide(
        ticker=ticker,
        price=price,
        data_quality=quality,
        long_term=long_term,
        hourly=hourly,
        dependency=dependency,
        setups=setups,
        execution=execution,
        min_rr=min_rr,
    )

    timeframe_summaries = {}
    for key in TIMEFRAME_ORDER:
        frame = frames.get(key)
        analysis = (long_term.get("timeframes") or {}).get(key)
        if key == "1H" and hourly.get("status") == "ok":
            analysis = hourly
        quality_entry = quality["timeframes"].get(key) or {}
        timeframe_summaries[key] = {
            "key": key,
            "label": TIMEFRAME_LABELS[key],
            "responsibility": TIMEFRAME_RESPONSIBILITY[key],
            "rows": 0 if frame is None else int(len(frame)),
            "status": (analysis or {}).get("status")
            or quality_entry.get("status", "missing"),
            "freshness": quality_entry.get("freshness"),
            "regime": (analysis or {}).get("regime"),
            "score": (analysis or {}).get("score"),
            "last_candle_timestamp": quality_entry.get("last_candle_timestamp"),
            "last_data_timestamp": quality_entry.get("last_data_timestamp"),
            "age_minutes": quality_entry.get("age_minutes"),
            "source": quality_entry.get("source"),
            "reason": quality_entry.get("reason"),
        }

    return {
        "ticker": ticker,
        "generated_at": now.isoformat(),
        "price": _r(price, 2),
        "market_open": market_open,
        "source": source_meta or {},
        "benchmark": {"ticker": benchmark_ticker, "note": benchmark_note},
        "data_quality": quality,
        "decision": result,
        "timeframes": timeframe_summaries,
        "long_term": long_term,
        "hourly": hourly,
        "dependency": dependency,
        "setups": setups,
        "execution": execution,
        "disclaimer": (
            "Educational research tool. No accuracy is promised. "
            "Confidence is uncalibrated until out-of-sample calibration exists."
        ),
    }
