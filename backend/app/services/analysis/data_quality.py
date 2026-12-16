"""Market-data quality assessment with explicit, non-optimistic statuses.

Statuses: LIVE, DELAYED, STALE, INCOMPLETE, UNAVAILABLE.

Rules:
* delayed or stale data is never labelled LIVE;
* rows with null OHLC are reported as gaps, never silently dropped;
* duplicate, out-of-order and future-dated candles are reported;
* missing sessions are reported as *possible* gaps because exchange holidays
  are not known to this module.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Final

import pandas as pd

from app.services.analysis.timeframes import (
    INTRADAY_MINUTES,
    MARKET_TIMEZONE,
    annotate_candle_state,
    validate_ohlcv,
)

LIVE: Final[str] = "LIVE"
DELAYED: Final[str] = "DELAYED"
STALE: Final[str] = "STALE"
INCOMPLETE: Final[str] = "INCOMPLETE"
UNAVAILABLE: Final[str] = "UNAVAILABLE"

STATUS_ORDER: Final[list[str]] = [UNAVAILABLE, INCOMPLETE, STALE, DELAYED, LIVE]

DAILY_STALE_DAYS: Final[float] = 5.0
INTRADAY_STALE_MINUTES: Final[float] = 20.0
INTRADAY_CLOSED_STALE_HOURS: Final[float] = 96.0


def _now_utc(now: datetime | None) -> datetime:
    value = now or datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _expected_interval(timeframe: str) -> timedelta:
    if timeframe in INTRADAY_MINUTES:
        return timedelta(minutes=INTRADAY_MINUTES[timeframe])
    if timeframe == "1D":
        return timedelta(days=1)
    if timeframe == "1W":
        return timedelta(days=7)
    if timeframe == "1MO":
        return timedelta(days=30)
    return timedelta(days=365)


def _possible_missing_sessions(frame: pd.DataFrame, timeframe: str) -> list[str]:
    """Return *possible* gaps. Holidays are unknown, so these are candidates."""
    if len(frame) < 2:
        return []
    timestamps = frame["timestamp"].dt.tz_convert(MARKET_TIMEZONE)
    gaps: list[str] = []
    if timeframe == "1D":
        for previous, current in zip(timestamps.iloc[:-1], timestamps.iloc[1:]):
            expected = previous.normalize() + pd.Timedelta(days=1)
            while expected < current.normalize():
                if expected.weekday() < 5:
                    gaps.append(expected.date().isoformat())
                expected += pd.Timedelta(days=1)
    elif timeframe in INTRADAY_MINUTES:
        interval = _expected_interval(timeframe)
        tolerance = interval * 2.5
        for previous, current in zip(timestamps.iloc[:-1], timestamps.iloc[1:]):
            if previous.date() != current.date():
                continue  # overnight / session boundary
            if current - previous > tolerance:
                gaps.append(current.isoformat())
    return gaps[:20]


def assess_candles(
    raw: pd.DataFrame | None,
    *,
    timeframe: str,
    now: datetime | None = None,
    market_open: bool | None = None,
    provider: str = "unknown",
    exchange: str = "NSE",
    instrument: str | None = None,
    receipt_time: datetime | None = None,
    provider_delay_minutes: float = 0.0,
    max_age_minutes: float | None = None,
) -> dict[str, Any]:
    """Assess one raw candle frame without hiding any defect."""
    now_utc = _now_utc(now)
    receipt = _now_utc(receipt_time) if receipt_time else now_utc
    base: dict[str, Any] = {
        "timeframe": timeframe,
        "provider": provider,
        "exchange": exchange,
        "instrument": instrument,
        "provider_timestamp": None,
        "backend_receipt_timestamp": receipt.isoformat(),
        "assessment_timestamp": now_utc.isoformat(),
        "rows": 0,
        "status": UNAVAILABLE,
        "issues": [],
        "possible_missing_sessions": [],
        "null_ohlc_rows": 0,
        "duplicate_timestamps": 0,
        "future_rows": 0,
        "last_completed_candle": None,
        "forming_candle": None,
        "age_minutes": None,
        "market_open": market_open,
    }

    if raw is None or len(raw) == 0:
        base["issues"].append("No candle data was provided.")
        return base

    frame = raw.copy()
    required = ["timestamp", "open", "high", "low", "close", "volume"]
    missing_columns = [column for column in required if column not in frame.columns]
    if missing_columns:
        base["issues"].append("Missing columns: " + ", ".join(missing_columns))
        return base

    base["rows"] = int(len(frame))
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    null_ohlc = frame[["open", "high", "low", "close"]].isna().any(axis=1)
    base["null_ohlc_rows"] = int(null_ohlc.sum())
    duplicates = int(frame["timestamp"].duplicated().sum())
    base["duplicate_timestamps"] = duplicates
    future = frame["timestamp"] > pd.Timestamp(now_utc) + _expected_interval(timeframe)
    base["future_rows"] = int(future.sum())

    clean = frame.dropna(subset=["timestamp", "open", "high", "low", "close"])
    clean = clean.drop_duplicates(subset=["timestamp"], keep="last").sort_values("timestamp")
    if clean.empty:
        base["issues"].append("Every row is either null or has an invalid timestamp.")
        return base

    base["provider_timestamp"] = pd.Timestamp(clean["timestamp"].iloc[-1]).isoformat()
    gaps = _possible_missing_sessions(clean.reset_index(drop=True), timeframe)
    base["possible_missing_sessions"] = gaps

    if base["null_ohlc_rows"]:
        base["issues"].append(
            f"{base['null_ohlc_rows']} row(s) have null OHLC and were NOT treated as candles."
        )
    if duplicates:
        base["issues"].append(f"{duplicates} duplicate timestamp(s); last value kept.")
    if base["future_rows"]:
        base["issues"].append(f"{base['future_rows']} row(s) are dated in the future.")
    if gaps:
        base["issues"].append(
            "Possible missing session(s): "
            + ", ".join(gaps[:8])
            + ("..." if len(gaps) > 8 else "")
            + " (exchange holidays are not known here)."
        )

    try:
        validated = validate_ohlcv(clean.reset_index(drop=True))
    except Exception as exc:  # noqa: BLE001 - reported, never hidden
        base["issues"].append(f"Candle validation failed: {exc}")
        return base

    annotated = annotate_candle_state(
        validated, timeframe, now=pd.Timestamp(now_utc), market_open=bool(market_open)
    )
    completed = annotated[annotated["completed"]]
    forming = annotated[~annotated["completed"]]
    if len(completed):
        last_completed = completed.iloc[-1]
        base["last_completed_candle"] = {
            "timestamp": pd.Timestamp(last_completed["timestamp"]).isoformat(),
            "close": round(float(last_completed["close"]), 4),
        }
    if len(forming):
        row = forming.iloc[-1]
        base["forming_candle"] = {
            "timestamp": pd.Timestamp(row["timestamp"]).isoformat(),
            "close": round(float(row["close"]), 4),
            "note": "Forming candle; never used for breakout or signal confirmation.",
        }

    last_timestamp = pd.Timestamp(validated["timestamp"].iloc[-1])
    age_minutes = (pd.Timestamp(now_utc) - last_timestamp).total_seconds() / 60.0
    base["age_minutes"] = round(age_minutes, 2)

    is_daily = timeframe not in INTRADAY_MINUTES
    if max_age_minutes is not None:
        stale_after = float(max_age_minutes)
    elif is_daily:
        stale_after = DAILY_STALE_DAYS * 24 * 60
    elif market_open:
        stale_after = INTRADAY_STALE_MINUTES
    else:
        stale_after = INTRADAY_CLOSED_STALE_HOURS * 60

    interval_minutes = _expected_interval(timeframe).total_seconds() / 60.0
    delayed = bool(
        provider_delay_minutes > 0
        or age_minutes > max(interval_minutes * 2.0, 5.0)
        or market_open is False
    )

    if (
        base["null_ohlc_rows"]
        or base["future_rows"]
        or gaps
        or duplicates
    ):
        status = INCOMPLETE
    elif age_minutes > stale_after:
        status = STALE
    elif market_open and timeframe in INTRADAY_MINUTES and len(forming) == 0:
        status = INCOMPLETE
        base["issues"].append(
            "Market is open but there is no forming candle; the latest bar may be missing."
        )
    elif delayed:
        status = DELAYED
    else:
        status = LIVE

    if status == STALE:
        base["issues"].append(
            f"Data age {age_minutes:.1f} min exceeds the {stale_after:.0f} min freshness limit."
        )
    if status == DELAYED:
        reason = (
            "Market is closed; the last value is a closing snapshot, not a live tick."
            if market_open is False
            else f"Data is delayed by {provider_delay_minutes:.0f} min or older than two bars."
        )
        base["issues"].append(reason)
    if status == LIVE and base["issues"]:
        # Defensive: never return LIVE when any defect was recorded.
        status = DELAYED
        base["issues"].append("Downgraded from LIVE because defects were recorded.")

    base["status"] = status
    base["data_freshness_note"] = (
        "LIVE requires a fresh, complete, in-session dataset. "
        "Delayed, stale and incomplete data is never labelled LIVE."
    )
    return base
