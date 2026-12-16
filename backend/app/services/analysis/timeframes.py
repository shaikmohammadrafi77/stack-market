"""Timeframe registry, validation and OHLCV aggregation.

No synthetic candles are created. Empty buckets are dropped, not filled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

import numpy as np
import pandas as pd

CANDLE_COLUMNS: Final[list[str]] = ["timestamp", "open", "high", "low", "close", "volume"]

# NSE sessions are defined in IST. Aggregation is done in IST and converted
# back to UTC so 1H/1D/1W/1MO/1Y buckets follow the exchange calendar rather
# than UTC midnight boundaries.
MARKET_TIMEZONE: Final[str] = "Asia/Kolkata"

# Duration of one candle for intraday timeframes (used for completion state).
INTRADAY_MINUTES: Final[dict[str, int]] = {
    "1MIN": 1,
    "5M": 5,
    "15M": 15,
    "30M": 30,
    "1H": 60,
}

TIMEFRAME_ORDER: Final[list[str]] = ["1Y", "1MO", "1W", "1D", "1H", "30M", "15M", "5M", "1MIN"]

TIMEFRAME_LABELS: Final[dict[str, str]] = {
    "1Y": "1Y",
    "1MO": "1Mo",
    "1W": "1W",
    "1D": "1D",
    "1H": "1H",
    "30M": "30m",
    "15M": "15m",
    "5M": "5m",
    "1MIN": "1m",
}

TIMEFRAME_RESPONSIBILITY: Final[dict[str, str]] = {
    "1Y": "Secular market structure",
    "1MO": "Primary trend",
    "1W": "Intermediate trend",
    "1D": "Trading bias and regime",
    "1H": "Candlestick intelligence",
    "30M": "Market dependency",
    "15M": "Relative strength persistence",
    "5M": "Entry setup and risk levels",
    "1MIN": "Execution timing only",
}

MIN_CANDLES: Final[dict[str, int]] = {
    "1Y": 3,
    "1MO": 18,
    "1W": 30,
    "1D": 60,
    "1H": 60,
    "30M": 60,
    "15M": 60,
    "5M": 60,
    "1MIN": 30,
}

ACCEPTED_TIMEFRAMES: Final[set[str]] = set(TIMEFRAME_ORDER)


@dataclass(frozen=True)
class TimeframeSpec:
    key: str
    label: str
    responsibility: str
    base: str
    kind: str  # minutes|period|raw
    amount: int | None = None
    period: str | None = None


TIMEFRAMES: Final[dict[str, TimeframeSpec]] = {
    "1Y": TimeframeSpec("1Y", "1Y", TIMEFRAME_RESPONSIBILITY["1Y"], "daily", "period", period="YE"),
    "1MO": TimeframeSpec(
        "1MO", "1Mo", TIMEFRAME_RESPONSIBILITY["1MO"], "daily", "period", period="ME"
    ),
    "1W": TimeframeSpec("1W", "1W", TIMEFRAME_RESPONSIBILITY["1W"], "daily", "period", period="W-FRI"),
    "1D": TimeframeSpec("1D", "1D", TIMEFRAME_RESPONSIBILITY["1D"], "daily", "raw"),
    "1H": TimeframeSpec("1H", "1H", TIMEFRAME_RESPONSIBILITY["1H"], "5m", "minutes", amount=60),
    "30M": TimeframeSpec("30M", "30m", TIMEFRAME_RESPONSIBILITY["30M"], "5m", "minutes", amount=30),
    "15M": TimeframeSpec("15M", "15m", TIMEFRAME_RESPONSIBILITY["15M"], "5m", "minutes", amount=15),
    "5M": TimeframeSpec("5M", "5m", TIMEFRAME_RESPONSIBILITY["5M"], "5m", "raw"),
    "1MIN": TimeframeSpec("1MIN", "1m", TIMEFRAME_RESPONSIBILITY["1MIN"], "1m", "raw"),
}


class CandleValidationError(ValueError):
    """Raised when an OHLCV frame fails basic integrity checks."""


def validate_ohlcv(df: pd.DataFrame | None, *, min_rows: int = 1) -> pd.DataFrame:
    """Return a cleaned frame or raise with a precise integrity error."""
    if df is None:
        raise CandleValidationError("No candle data was provided.")
    if not isinstance(df, pd.DataFrame):
        raise CandleValidationError("Candle data must be a DataFrame.")

    missing = [column for column in CANDLE_COLUMNS if column not in df.columns]
    if missing:
        raise CandleValidationError(f"Candle data is missing columns: {', '.join(missing)}")

    frame = df[CANDLE_COLUMNS].copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"])
    frame = frame.replace([np.inf, -np.inf], np.nan).dropna(subset=["close"])
    frame = frame[frame["close"] > 0]
    frame["volume"] = frame["volume"].fillna(0.0).clip(lower=0.0)

    invalid_range = (frame["high"] < frame[["open", "close"]].max(axis=1)) | (
        frame["low"] > frame[["open", "close"]].min(axis=1)
    )
    if invalid_range.any():
        raise CandleValidationError("Candle data contains high/low values inconsistent with open/close.")
    if (frame["high"] < frame["low"]).any():
        raise CandleValidationError("Candle data contains high < low.")

    frame = (
        frame.drop_duplicates(subset=["timestamp"], keep="last")
        .sort_values("timestamp")
        .reset_index(drop=True)
    )
    if len(frame) < min_rows:
        raise CandleValidationError(
            f"Not enough candles: got {len(frame)}, need at least {min_rows}."
        )

    frame.attrs = dict(df.attrs)
    return frame


def _resample_ist(
    frame: pd.DataFrame,
    rule: str,
    *,
    align_to_session: bool = False,
    label_with_first_bar: bool = False,
) -> pd.DataFrame:
    """Resample OHLCV in Asia/Kolkata, returning UTC-aware timestamps.

    With ``align_to_session`` the buckets start at the NSE open (09:15 IST),
    so 1H candles are 09:15-10:15 rather than UTC-aligned 08:30-09:30.
    ``label_with_first_bar`` timestamps each bucket with its first observed
    bar, which avoids future-dated labels for weekly/monthly/yearly candles.
    """
    offset = pd.Timedelta(hours=9, minutes=15) if align_to_session else pd.Timedelta(0)
    indexed = frame.set_index("timestamp")
    indexed.index = indexed.index.tz_convert(MARKET_TIMEZONE) - offset
    aggregated = (
        indexed.resample(rule)
        .agg(
            {
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        .dropna(subset=["open", "high", "low", "close"])
    )
    if label_with_first_bar and len(aggregated):
        first_seen = indexed.index.to_series().resample(rule).min()
        aggregated.index = first_seen.loc[aggregated.index]
    aggregated.index = (aggregated.index + offset).tz_convert("UTC")
    return aggregated.reset_index()


def aggregate_minutes(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Aggregate intraday bars into N-minute buckets aligned to the NSE open."""
    if minutes <= 0:
        raise ValueError("minutes must be positive")
    frame = validate_ohlcv(df)
    if minutes == 1:
        return frame

    aggregated = _resample_ist(frame, f"{minutes}min", align_to_session=True)
    aggregated.attrs = dict(df.attrs)
    aggregated.attrs["aggregated_from"] = "minutes"
    aggregated.attrs["aggregation_minutes"] = minutes
    aggregated.attrs["label_method"] = "bucket_start"
    aggregated.attrs["last_observed_timestamp"] = pd.Timestamp(
        frame["timestamp"].iloc[-1]
    ).isoformat()
    aggregated.attrs["first_observed_timestamp"] = pd.Timestamp(
        frame["timestamp"].iloc[0]
    ).isoformat()
    return aggregated


def aggregate_period(df: pd.DataFrame, period: str) -> pd.DataFrame:
    """Aggregate daily bars to weekly/monthly/yearly candles (IST calendar)."""
    frame = validate_ohlcv(df)
    aggregated = _resample_ist(frame, period, label_with_first_bar=True)
    aggregated.attrs = dict(df.attrs)
    aggregated.attrs["aggregated_from"] = "daily"
    aggregated.attrs["aggregation_period"] = period
    aggregated.attrs["label_method"] = "first_bar_in_bucket"
    # The candle label is the first bar of the bucket, but freshness must use
    # the last underlying observation. Otherwise a current yearly candle looks
    # 350 days old and is incorrectly marked stale.
    aggregated.attrs["last_observed_timestamp"] = pd.Timestamp(
        frame["timestamp"].iloc[-1]
    ).isoformat()
    aggregated.attrs["first_observed_timestamp"] = pd.Timestamp(
        frame["timestamp"].iloc[0]
    ).isoformat()
    return aggregated


def annotate_candle_state(
    df: pd.DataFrame,
    timeframe: str,
    *,
    now: pd.Timestamp | None = None,
    market_open: bool = True,
) -> pd.DataFrame:
    """Add a ``completed`` column distinguishing closed candles from the forming one.

    Intraday candles are complete once their bucket end has passed. Daily and
    longer candles are forming only while the current IST period is open and
    the candle belongs to that period. Nothing is dropped or filled.
    """
    key = ensure_timeframe(timeframe)
    frame = validate_ohlcv(df).copy()
    current_utc = pd.Timestamp(now or pd.Timestamp.now(tz="UTC"))
    if current_utc.tzinfo is None:
        current_utc = current_utc.tz_localize("UTC")
    current = current_utc.tz_convert(MARKET_TIMEZONE)
    stamps = frame["timestamp"].dt.tz_convert(MARKET_TIMEZONE)
    completed = pd.Series(True, index=frame.index)

    if key in INTRADAY_MINUTES:
        bucket_end = frame["timestamp"] + pd.Timedelta(minutes=INTRADAY_MINUTES[key])
        completed = bucket_end <= current_utc
    elif market_open and len(frame):
        last = stamps.iloc[-1]
        if key == "1D":
            same_period = last.date() == current.date()
        elif key == "1W":
            same_period = last.isocalendar()[:2] == current.isocalendar()[:2]
        elif key == "1MO":
            same_period = (last.year, last.month) == (current.year, current.month)
        else:  # 1Y
            same_period = last.year == current.year
        if same_period:
            completed.iloc[-1] = False

    frame["completed"] = completed.astype(bool)
    frame.attrs = dict(df.attrs)
    frame.attrs["timeframe"] = key
    frame.attrs["forming_rows"] = int((~frame["completed"]).sum())
    return frame


def build_frames(
    *, daily: pd.DataFrame, five_minute: pd.DataFrame, one_minute: pd.DataFrame | None = None
) -> dict[str, pd.DataFrame]:
    """Build all nine timeframe frames from the minimum raw datasets."""
    frames: dict[str, pd.DataFrame] = {
        "1D": validate_ohlcv(daily),
        "1MO": aggregate_period(daily, "ME"),
        "1W": aggregate_period(daily, "W-FRI"),
        "1Y": aggregate_period(daily, "YE"),
        "5M": validate_ohlcv(five_minute),
    }
    for key, minutes in (("1H", 60), ("30M", 30), ("15M", 15)):
        frames[key] = aggregate_minutes(five_minute, minutes)
    if one_minute is not None and len(one_minute) > 0:
        frames["1MIN"] = validate_ohlcv(one_minute)
    return frames


def timeframe_meta(key: str, df: pd.DataFrame, *, source: str | None = None) -> dict[str, Any]:
    spec = TIMEFRAMES[key]
    return {
        "key": key,
        "label": spec.label,
        "responsibility": spec.responsibility,
        "source": source or df.attrs.get("source"),
        "rows": int(len(df)),
        "minimum_rows": MIN_CANDLES[key],
        "start": pd.Timestamp(df["timestamp"].iloc[0]).isoformat() if len(df) else None,
        "end": pd.Timestamp(df["timestamp"].iloc[-1]).isoformat() if len(df) else None,
    }


def ensure_timeframe(key: str) -> str:
    normalized = (key or "").strip().upper()
    aliases = {"1MO": "1MO", "1M": "1MO", "1MONTH": "1MO", "1MIN": "1MIN", "1M1": "1MIN"}
    normalized = aliases.get(normalized, normalized)
    if normalized not in ACCEPTED_TIMEFRAMES:
        raise ValueError(
            f"Unsupported timeframe '{key}'. Use one of: {', '.join(TIMEFRAME_ORDER)}."
        )
    return normalized
