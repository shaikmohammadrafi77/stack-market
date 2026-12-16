"""Market-data acquisition for multi-timeframe analysis.

Two providers are supported, selected by the existing ``DATA_SOURCE`` policy:

* ``upstox``  -> Upstox v3 historical/intraday candles (requires an access token)
* anything else -> the existing shared Yahoo ingest (``ml.src.ingest``)

The service never fabricates candles. Missing datasets are reported as missing
in the returned metadata so the decision engine can return NO TRADE.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final

import pandas as pd

from app.core.config import Settings

logger = logging.getLogger(__name__)

IST: Final[timezone] = timezone(timedelta(hours=5, minutes=30))
MARKET_OPEN: Final[tuple[int, int]] = (9, 15)
MARKET_CLOSE: Final[tuple[int, int]] = (15, 30)

DAILY_TTL_SECONDS: Final[int] = 6 * 60 * 60
FIVE_MINUTE_TTL_SECONDS: Final[int] = 60
ONE_MINUTE_TTL_SECONDS: Final[int] = 15
BENCHMARK_TICKER: Final[str] = "^NSEI"

# Explicit benchmark choice per analysed instrument. A ticker is never
# silently swapped: every response carries the benchmark ticker and a note.
BENCHMARK_BY_TICKER: Final[dict[str, tuple[str, str]]] = {
    "^NSEI": (
        "^NSEBANK",
        "NIFTY 50 is the primary market benchmark. For NIFTY 50 itself, BANK NIFTY "
        "(^NSEBANK) is used as an explicitly identified correlated Indian index because "
        "both have verified instrument mappings. This is not a silent substitution.",
    ),
    "^NSEBANK": (
        "^NSEI",
        "BANK NIFTY is benchmarked against NIFTY 50 (explicitly identified).",
    ),
    "^BSESN": (
        "^NSEI",
        "SENSEX is benchmarked against NIFTY 50 (explicitly identified).",
    ),
}


def benchmark_for(ticker: str) -> tuple[str, str]:
    """Return the explicitly identified benchmark ticker and its note."""
    normalized = (ticker or "").strip().upper()
    if normalized in BENCHMARK_BY_TICKER:
        return BENCHMARK_BY_TICKER[normalized]
    return (
        BENCHMARK_TICKER,
        "NIFTY 50 is the broad Indian market benchmark for this instrument.",
    )

_DAILY_10Y: Final[str] = "10y"
_FIVE_MINUTE_PERIOD: Final[str] = "1mo"
_ONE_MINUTE_PERIOD: Final[str] = "5d"


class MarketDataUnavailable(ValueError):
    """Raised when a dataset cannot be obtained without inventing values."""


def market_status(now: datetime | None = None) -> dict[str, Any]:
    """Return NSE session status for the current (or supplied) instant."""
    now = now or datetime.now(UTC)
    ist = now.astimezone(IST)
    minutes = ist.hour * 60 + ist.minute
    open_minutes = MARKET_OPEN[0] * 60 + MARKET_OPEN[1]
    close_minutes = MARKET_CLOSE[0] * 60 + MARKET_CLOSE[1]
    is_weekday = ist.weekday() < 5
    is_open = bool(is_weekday and open_minutes <= minutes < close_minutes)
    return {
        "market_open": is_open,
        "ist_time": ist.isoformat(),
        "utc_time": now.astimezone(UTC).isoformat(),
        "session": "regular" if is_open else "closed",
        "session_hours_ist": "09:15-15:30",
    }


class _TTLCache:
    """Small thread-safe TTL cache with per-key single-flight locks."""

    def __init__(self) -> None:
        self._data: dict[tuple, tuple[float, pd.DataFrame]] = {}
        self._locks: dict[tuple, threading.Lock] = {}
        self._guard = threading.Lock()

    def get(self, key: tuple) -> tuple[pd.DataFrame, bool] | None:
        with self._guard:
            item = self._data.get(key)
        if item is None:
            return None
        expires_at, frame = item
        if time.time() >= expires_at:
            return None
        copy = frame.copy()
        copy.attrs = dict(frame.attrs)
        copy.attrs["cache_hit"] = True
        return copy, True

    def put(self, key: tuple, frame: pd.DataFrame, ttl: int) -> None:
        with self._guard:
            self._data[key] = (time.time() + ttl, frame.copy())

    def lock(self, key: tuple) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def clear(self) -> None:
        with self._guard:
            self._data.clear()


class MarketDataService:
    """Fetch daily/5m/1m candles with caching and honest metadata."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._cache = _TTLCache()
        self._provider: Any | None = None

    # -- provider plumbing -------------------------------------------------
    @property
    def source(self) -> str:
        """Default provider for metadata (per-ticker resolution may differ)."""
        if (self.settings.data_source or "").lower() == "upstox":
            return "upstox"
        if (self.settings.data_source or "").lower() == "auto" and self.settings.upstox_access_token:
            return "upstox"
        return "yahoo"

    def _source_for(self, ticker: str) -> str:
        """Pick a provider without silently losing Yahoo-only tickers.

        ``auto`` prefers Upstox when a token is configured *and* the ticker has
        a verified instrument key; otherwise it keeps the existing Yahoo path.
        """
        requested = (self.settings.data_source or "").lower()
        if requested == "upstox":
            return "upstox"
        if (
            requested == "auto"
            and self.settings.upstox_access_token
            and self._resolve_key(ticker) is not None
        ):
            return "upstox"
        return "yahoo"

    def _upstox_provider(self) -> Any:
        if self._provider is None:
            from app.services.providers.upstox_provider import UpstoxProvider

            self._provider = UpstoxProvider(self.settings.upstox_access_token)
        return self._provider

    def _resolve_key(self, ticker: str) -> str | None:
        """Resolve an Upstox instrument key for ``ticker`` (known map or NSE master)."""
        from app.services.analysis.universe import instrument_key_for

        return instrument_key_for(ticker)

    def _sync_ingest_env(self) -> None:
        import os

        os.environ["APP_ENV"] = self.settings.app_env
        os.environ["DATA_SOURCE"] = self.settings.data_source
        os.environ["YF_TIMEOUT_SECONDS"] = str(self.settings.yf_timeout_seconds)
        os.environ["PRICE_CACHE_TTL_SECONDS"] = str(self.settings.price_cache_ttl_seconds)

    def _yahoo(self, ticker: str, period: str, interval: str) -> pd.DataFrame:
        self._sync_ingest_env()
        try:
            from ml.src.ingest import download_ohlcv
        except Exception:  # noqa: BLE001 - running from backend/ without repo root on path
            repo_root = Path(__file__).resolve().parents[4]
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            try:
                from ml.src.ingest import download_ohlcv  # type: ignore
            except Exception as exc:  # noqa: BLE001
                raise MarketDataUnavailable(
                    "Shared ML ingest module (ml.src.ingest) is unavailable."
                ) from exc

        try:
            frame = download_ohlcv(
                ticker=ticker,
                period=period,
                interval=interval,
                allow_fallback=self.settings.fallback_allowed,
            )
        except ValueError as exc:
            raise MarketDataUnavailable(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Yahoo data fetch failed for {ticker}: {exc}") from exc

        if frame is None or frame.empty:
            raise MarketDataUnavailable(f"No candles returned for {ticker}.")
        frame.attrs["delayed"] = True
        return frame

    def _cached(self, key: tuple, ttl: int, loader: Any) -> pd.DataFrame:
        cached = self._cache.get(key)
        if cached is not None:
            return cached[0]
        with self._cache.lock(key):
            cached = self._cache.get(key)
            if cached is not None:
                return cached[0]
            frame = loader()
            frame.attrs["fetched_at"] = datetime.now(UTC).isoformat()
            self._cache.put(key, frame, ttl)
            copy = frame.copy()
            copy.attrs = dict(frame.attrs)
            copy.attrs["cache_hit"] = False
            return copy

    # -- public datasets ---------------------------------------------------
    def get_daily(self, ticker: str) -> pd.DataFrame:
        provider = self._source_for(ticker)
        key = (provider, ticker.upper(), "1d")
        if provider == "upstox":
            return self._cached(
                key, DAILY_TTL_SECONDS, lambda: self._upstox_daily(ticker)
            )
        return self._cached(
            key,
            DAILY_TTL_SECONDS,
            lambda: self._yahoo(ticker, _DAILY_10Y, "1d"),
        )

    def _upstox_daily(self, ticker: str) -> pd.DataFrame:
        provider = self._upstox_provider()
        instrument_key = self._resolve_key(ticker)
        if instrument_key is None:
            raise MarketDataUnavailable(
                f"'{ticker}' has no verified Upstox instrument key. "
                "Set DATA_SOURCE to a Yahoo source or add a verified mapping."
            )
        return provider.fetch_daily_candles(ticker, instrument_key=instrument_key)

    def get_5m(self, ticker: str) -> pd.DataFrame:
        provider = self._source_for(ticker)
        key = (provider, ticker.upper(), "5m")
        if provider == "upstox":
            return self._cached(
                key, FIVE_MINUTE_TTL_SECONDS, lambda: self._upstox_5m(ticker)
            )
        return self._cached(
            key,
            FIVE_MINUTE_TTL_SECONDS,
            lambda: self._yahoo(ticker, _FIVE_MINUTE_PERIOD, "5m"),
        )

    def _upstox_5m(self, ticker: str) -> pd.DataFrame:
        provider = self._upstox_provider()
        instrument_key = self._resolve_key(ticker)
        if instrument_key is None:
            raise MarketDataUnavailable(
                f"'{ticker}' has no verified Upstox instrument key."
            )
        return provider.fetch_minute_candles(
            ticker, minutes=5, lookback_days=30, instrument_key=instrument_key
        )

    def get_1m(self, ticker: str) -> pd.DataFrame:
        provider = self._source_for(ticker)
        key = (provider, ticker.upper(), "1m")
        if provider == "upstox":
            return self._cached(
                key, ONE_MINUTE_TTL_SECONDS, lambda: self._upstox_1m(ticker)
            )
        return self._cached(
            key,
            ONE_MINUTE_TTL_SECONDS,
            lambda: self._yahoo(ticker, _ONE_MINUTE_PERIOD, "1m"),
        )

    def _upstox_1m(self, ticker: str) -> pd.DataFrame:
        provider = self._upstox_provider()
        instrument_key = self._resolve_key(ticker)
        if instrument_key is None:
            raise MarketDataUnavailable(
                f"'{ticker}' has no verified Upstox instrument key."
            )
        return provider.fetch_minute_candles(
            ticker, minutes=1, lookback_days=5, instrument_key=instrument_key
        )

    # -- composite bundle --------------------------------------------------
    def load_analysis_bundle(
        self, ticker: str, *, include_benchmark: bool = True
    ) -> dict[str, Any]:
        """Fetch every dataset needed for a full nine-timeframe analysis."""
        errors: dict[str, str] = {}

        def attempt(name: str, loader: Any) -> pd.DataFrame | None:
            try:
                return loader()
            except Exception as exc:  # noqa: BLE001 - reported, never replaced with fake data
                errors[name] = str(exc)
                logger.warning("Dataset %s unavailable for %s: %s", name, ticker, exc)
                return None

        daily = attempt("daily", lambda: self.get_daily(ticker))
        if daily is None:
            raise MarketDataUnavailable(
                f"Daily candles are unavailable for '{ticker}': {errors.get('daily', 'unknown error')}"
            )

        bundle: dict[str, Any] = {
            "ticker": ticker,
            "daily": daily,
            "five_minute": attempt("five_minute", lambda: self.get_5m(ticker)),
            "one_minute": attempt("one_minute", lambda: self.get_1m(ticker)),
            "benchmark": None,
            "errors": errors,
            "market": market_status(),
            "source": {
                "provider": self._source_for(ticker),
                "daily": daily.attrs.get("source"),
                "daily_note": daily.attrs.get("source_note"),
                "delayed": bool(daily.attrs.get("delayed", self._source_for(ticker) != "upstox")),
            },
        }

        benchmark_ticker, benchmark_note = benchmark_for(ticker)
        bundle["benchmark_ticker"] = benchmark_ticker
        bundle["benchmark_note"] = benchmark_note
        bundle["source"]["benchmark"] = benchmark_ticker
        bundle["source"]["benchmark_note"] = benchmark_note
        if include_benchmark:
            bundle["benchmark"] = {
                "ticker": benchmark_ticker,
                "note": benchmark_note,
                "daily": attempt(
                    "benchmark_daily", lambda: self.get_daily(benchmark_ticker)
                ),
                "five_minute": attempt(
                    "benchmark_five_minute", lambda: self.get_5m(benchmark_ticker)
                ),
                "one_minute": attempt(
                    "benchmark_one_minute", lambda: self.get_1m(benchmark_ticker)
                ),
            }
        return bundle
