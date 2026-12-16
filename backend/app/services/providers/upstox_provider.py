"""Upstox v3 market-data provider.

Fetches 5-minute OHLCV candles for NSE equities and indices and normalises them
to the same DataFrame contract as the existing yfinance ingest path:

- columns: ``timestamp, open, high, low, close, volume`` (in that order)
- index: a clean ``RangeIndex`` (0..n-1), sorted ascending by timestamp
- ``timestamp``: timezone-aware ``datetime64[ns, UTC]``
- ``df.attrs["source"]`` / ``df.attrs["source_note"]`` / ``df.attrs["currency"]``

Docs: https://upstox.com/developer/api-documentation/v3/get-historical-candle-data
Intraday: https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data
Quotes: https://upstox.com/developer/api-documentation/get-market-quote-ohlc-v3

The access token is read from settings/env and is never logged or included in
exception messages.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Final
from urllib.parse import quote as url_quote

import pandas as pd
import requests

logger = logging.getLogger(__name__)

UPSTOX_API_BASE: Final[str] = "https://api.upstox.com"
DEFAULT_TIMEOUT_SECONDS: Final[float] = 10.0
_CANDLE_COLUMNS: Final[list[str]] = ["timestamp", "open", "high", "low", "close", "volume"]
# Upstox candle timestamps are IST (+05:30). A fixed offset avoids a tzdata
# dependency on Windows.
_IST: Final[timezone] = timezone(timedelta(hours=5, minutes=30))

# Single source of truth for ticker -> Upstox instrument key.
# ISINs verified against the published Upstox NSE instrument file
# (https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz).
TICKER_TO_INSTRUMENT_KEY: Final[dict[str, str]] = {
    "^NSEI": "NSE_INDEX|Nifty 50",
    "RELIANCE.NS": "NSE_EQ|INE002A01018",
    "TCS.NS": "NSE_EQ|INE467B01029",
    "HDFCBANK.NS": "NSE_EQ|INE040A01034",
    "ICICIBANK.NS": "NSE_EQ|INE090A01021",
    "INFY.NS": "NSE_EQ|INE009A01021",
    "SBIN.NS": "NSE_EQ|INE062A01020",
    "BHARTIARTL.NS": "NSE_EQ|INE397D01024",
    "ITC.NS": "NSE_EQ|INE154A01025",
    "LT.NS": "NSE_EQ|INE018A01030",
    "AXISBANK.NS": "NSE_EQ|INE238A01034",
    "KOTAKBANK.NS": "NSE_EQ|INE237A01036",
    "HINDUNILVR.NS": "NSE_EQ|INE030A01027",
    "MARUTI.NS": "NSE_EQ|INE585B01010",
    "ASIANPAINT.NS": "NSE_EQ|INE021A01026",
    "BAJFINANCE.NS": "NSE_EQ|INE296A01032",
    "WIPRO.NS": "NSE_EQ|INE075A01022",
    "SUNPHARMA.NS": "NSE_EQ|INE044A01036",
    "ADANIENT.NS": "NSE_EQ|INE423A01024",
}


class _UpstoxNotFoundError(ValueError):
    """Raised when Upstox returns HTTP 404 (e.g. no intraday data yet)."""


def resolve_instrument_key(ticker: str) -> str:
    """Map an app-format ticker (``RELIANCE.NS``, ``^NSEI``) to an Upstox key.

    A bare NSE symbol such as ``RELIANCE`` is treated as ``RELIANCE.NS``.
    Unknown symbols raise ``ValueError`` with the supported list.
    """
    normalized = (ticker or "").strip().upper()
    if not normalized:
        raise ValueError("Ticker must not be empty.")

    key = TICKER_TO_INSTRUMENT_KEY.get(normalized)
    if key is None and "." not in normalized and not normalized.startswith("^"):
        key = TICKER_TO_INSTRUMENT_KEY.get(f"{normalized}.NS")

    if key is None:
        supported = ", ".join(sorted(TICKER_TO_INSTRUMENT_KEY))
        raise ValueError(
            f"Ticker '{normalized}' is not mapped to an Upstox instrument key. "
            f"Supported tickers: {supported}."
        )
    return key


class UpstoxProvider:
    """Small, dependency-free client for the Upstox v3 candle/quote endpoints."""

    def __init__(
        self,
        access_token: str | None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = 1,
    ):
        token = (access_token or "").strip()
        if not token:
            raise ValueError(
                "Upstox access token is not configured. Set UPSTOX_ACCESS_TOKEN "
                "(run backend/scripts/upstox_login.py to generate one)."
            )
        self._access_token = token
        self._timeout = timeout
        self._max_retries = max(0, max_retries)

    def __repr__(self) -> str:  # pragma: no cover - trivial, keeps token hidden
        return f"UpstoxProvider(timeout={self._timeout}, max_retries={self._max_retries})"

    def _get_json(self, path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET a JSON payload, retrying once on network/server errors.

        The Authorization header is attached here and is never logged.
        """
        url = f"{UPSTOX_API_BASE}{path}"
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._access_token}",
        }
        attempts = self._max_retries + 1
        last_error: Exception | None = None
        endpoint = path.split("?", 1)[0]

        for attempt in range(1, attempts + 1):
            try:
                response = requests.get(url, headers=headers, params=params, timeout=self._timeout)
            except requests.RequestException as exc:
                last_error = exc
                logger.warning(
                    "Upstox network error (attempt %s/%s, endpoint=%s): %s",
                    attempt,
                    attempts,
                    endpoint,
                    type(exc).__name__,
                )
                continue

            if response.status_code == 401:
                raise ValueError(
                    "Upstox rejected the access token (HTTP 401). Tokens expire at 3:30 AM IST; "
                    "run backend/scripts/upstox_login.py to refresh it."
                )
            if response.status_code == 404:
                raise _UpstoxNotFoundError(
                    f"Upstox returned no data (HTTP 404) for endpoint {endpoint}."
                )
            if response.status_code >= 500 and attempt < attempts:
                last_error = RuntimeError(f"HTTP {response.status_code}")
                logger.warning(
                    "Upstox server error (attempt %s/%s, endpoint=%s): HTTP %s",
                    attempt,
                    attempts,
                    endpoint,
                    response.status_code,
                )
                continue

            try:
                response.raise_for_status()
            except requests.HTTPError as exc:
                raise RuntimeError(
                    f"Upstox API request failed with HTTP {response.status_code} for {endpoint}."
                ) from exc

            try:
                payload = response.json()
            except ValueError as exc:
                raise RuntimeError("Upstox API returned a non-JSON response.") from exc
            if not isinstance(payload, dict):
                raise RuntimeError("Upstox API returned an unexpected response shape.")
            return payload

        reason = type(last_error).__name__ if last_error is not None else "unknown error"
        raise RuntimeError(
            f"Upstox API request failed after {attempts} attempt(s) for {endpoint}: {reason}."
        )

    @staticmethod
    def _extract_candles(payload: dict[str, Any]) -> list[list[Any]]:
        if payload.get("status") not in (None, "", "success"):
            raise RuntimeError(f"Upstox API returned status={payload.get('status')!r}.")
        data = payload.get("data") or {}
        candles = data.get("candles") or []
        if not isinstance(candles, list):
            raise RuntimeError("Upstox API returned an unexpected candles payload.")
        # Each candle: [timestamp, open, high, low, close, volume, open_interest]
        return [
            candle for candle in candles if isinstance(candle, (list, tuple)) and len(candle) >= 6
        ]

    def fetch_5m_candles(self, ticker: str, *, lookback_days: int = 7) -> pd.DataFrame:
        """Return the last few days of 5-minute candles for ``ticker``.

        Combines the v3 historical endpoint (previous sessions) with the v3
        intraday endpoint (current session) so the latest bars are included.
        """
        instrument_key = resolve_instrument_key(ticker)
        encoded_key = url_quote(instrument_key, safe="")

        today_ist = datetime.now(_IST).date()
        from_date = (today_ist - timedelta(days=max(1, lookback_days))).isoformat()
        to_date = today_ist.isoformat()

        historical_path = f"/v3/historical-candle/{encoded_key}/minutes/5/{to_date}/{from_date}"
        candles = list(self._extract_candles(self._get_json(historical_path)))

        intraday_path = f"/v3/historical-candle/intraday/{encoded_key}/minutes/5"
        try:
            candles.extend(self._extract_candles(self._get_json(intraday_path)))
        except _UpstoxNotFoundError:
            # No current-session data (holiday/outside market hours). Historical
            # candles are still usable.
            logger.info("No Upstox intraday candles available for %s", instrument_key)

        if not candles:
            raise ValueError(
                f"No 5-minute candles returned by Upstox for '{ticker}' ({instrument_key}). "
                "The symbol may be inactive or outside market hours."
            )

        frame = pd.DataFrame(
            [
                {
                    "timestamp": candle[0],
                    "open": candle[1],
                    "high": candle[2],
                    "low": candle[3],
                    "close": candle[4],
                    "volume": candle[5],
                }
                for candle in candles
            ]
        )
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
        for column in ("open", "high", "low", "close", "volume"):
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

        frame = (
            frame.dropna(subset=["timestamp", "close"])
            .drop_duplicates(subset=["timestamp"], keep="last")
            .sort_values("timestamp")
            .reset_index(drop=True)
        )
        frame = frame[_CANDLE_COLUMNS]

        if frame.empty:
            raise ValueError(
                f"Upstox returned no usable 5-minute candles for '{ticker}' ({instrument_key})."
            )

        frame.attrs["source"] = "upstox"
        frame.attrs["source_note"] = (
            f"Live/historical 5-minute candles from Upstox API v3 for {instrument_key} "
            f"(IST timestamps converted to UTC, timeout={self._timeout:g}s)."
        )
        frame.attrs["currency"] = "INR"
        return frame

    def fetch_market_quote(self, ticker: str, *, interval: str = "I1") -> dict[str, Any]:
        """Return a normalised OHLC quote (default: current 1-minute candle)."""
        instrument_key = resolve_instrument_key(ticker)
        payload = self._get_json(
            "/v3/market-quote/ohlc",
            params={"instrument_key": instrument_key, "interval": interval},
        )
        data = payload.get("data") or {}
        if not isinstance(data, dict) or not data:
            raise ValueError(
                f"No market quote returned by Upstox for '{ticker}' ({instrument_key})."
            )
        quote = next(iter(data.values()))
        if not isinstance(quote, dict):
            raise RuntimeError("Upstox API returned an unexpected market-quote payload.")
        live = quote.get("live_ohlc") or {}
        return {
            "instrument_key": instrument_key,
            "last_price": quote.get("last_price"),
            "open": live.get("open"),
            "high": live.get("high"),
            "low": live.get("low"),
            "close": live.get("close"),
            "volume": live.get("volume"),
            "quote_ts_ms": live.get("ts"),
        }
