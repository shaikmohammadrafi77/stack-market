"""Shared synthetic OHLCV builders for analysis tests (no network)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd


def make_frame(
    rows: int,
    *,
    freq: str = "5min",
    start: float = 100.0,
    step: float = 0.05,
    volume: float = 10_000.0,
    end: datetime | None = None,
    wobble: float = 0.15,
) -> pd.DataFrame:
    """Deterministic OHLCV frame ending shortly before ``end`` (default: now)."""
    end = end or (datetime.now(UTC) - timedelta(minutes=1))
    timestamps = pd.date_range(end=end, periods=rows, freq=freq)
    opens: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    volumes: list[float] = []
    for index in range(rows):
        close = start + step * index
        open_ = close - step / 2.0
        opens.append(open_)
        closes.append(close)
        highs.append(max(open_, close) + wobble)
        lows.append(min(open_, close) - wobble)
        volumes.append(volume)
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
        }
    )


def frame_with_candle(
    rows: int = 60,
    *,
    candle: dict[str, float],
    position: int = -2,
    freq: str = "5min",
    end: datetime | None = None,
) -> pd.DataFrame:
    """Return a downtrending frame with one injected candle at ``position``."""
    frame = make_frame(rows, freq=freq, start=120.0, step=-0.15, end=end)
    index = position if position >= 0 else rows + position
    frame.loc[index, "open"] = candle["open"]
    frame.loc[index, "high"] = candle["high"]
    frame.loc[index, "low"] = candle["low"]
    frame.loc[index, "close"] = candle["close"]
    if "volume" in candle:
        frame.loc[index, "volume"] = candle["volume"]
    return frame


def monthly_uptrend(rows: int = 300) -> pd.DataFrame:
    return make_frame(rows, freq="D", start=100.0, step=0.4, wobble=0.8)
