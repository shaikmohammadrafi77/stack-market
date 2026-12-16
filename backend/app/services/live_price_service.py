"""Live price service: per-instrument 2-second cache + NSE market-hours helper.

The service wraps the existing :class:`UpstoxProvider` (LTP Quotes V3) and is
used by ``GET /api/live/{ticker}``. Design notes:

- Cache is keyed by the resolved Upstox instrument key, so ``RELIANCE`` and
  ``RELIANCE.NS`` share one entry and one upstream request.
- Entries live for :data:`LIVE_CACHE_TTL_SECONDS` (2 seconds) and are never
  written for authentication failures or invalid/empty upstream responses.
- A per-instrument lock serialises concurrent cache misses, so multiple
  browser tabs polling the same ticker produce at most one Upstox request.
- The endpoint that calls this service is a sync FastAPI handler (runs in the
  threadpool), so plain :mod:`threading` primitives are appropriate.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from app.core.config import Settings
from app.services.providers.upstox_provider import UpstoxProvider, resolve_instrument_key

logger = logging.getLogger(__name__)

# Fixed IST offset: avoids a tzdata dependency on Windows (same approach as the
# Upstox provider).
IST = timezone(timedelta(hours=5, minutes=30))
NSE_OPEN_MINUTES = 9 * 60 + 15
NSE_CLOSE_MINUTES = 15 * 60 + 30
LIVE_CACHE_TTL_SECONDS = 2.0


def _ensure_aware(moment: datetime) -> datetime:
    """Treat naive datetimes as UTC so the helper is safe to call from tests."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def is_nse_market_open(now: datetime | None = None) -> bool:
    """Return ``True`` during the NSE regular session.

    Session: Monday-Friday, 09:15 (inclusive) to 15:30 (exclusive) IST.
    Exchange holidays are not modelled. Any timezone-aware datetime is
    converted to IST first, so this helper is independently testable.
    """
    moment = _ensure_aware(now or datetime.now(UTC)).astimezone(IST)
    if moment.weekday() >= 5:  # Saturday/Sunday
        return False
    minutes = moment.hour * 60 + moment.minute
    return NSE_OPEN_MINUTES <= minutes < NSE_CLOSE_MINUTES


@dataclass(frozen=True)
class _CacheEntry:
    instrument_key: str
    last_price: float
    previous_close: float | None
    fetched_at: datetime
    stored_at: float  # monotonic clock reading, used for TTL checks


class LivePriceService:
    """Fetch and cache the latest Upstox LTP quote for one instrument."""

    def __init__(
        self,
        *,
        ttl_seconds: float = LIVE_CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        # ``clock`` is injectable so tests can advance time deterministically.
        self.clock = clock
        self.now_fn = now_fn or (lambda: datetime.now(UTC))

        self._cache: dict[str, _CacheEntry] = {}
        self._cache_lock = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    # ---------- cache helpers ----------

    def reset(self) -> None:
        """Drop all cached quotes (used by tests and manual refresh tooling)."""
        with self._cache_lock:
            self._cache.clear()
        with self._locks_lock:
            self._locks.clear()

    def _read_cache(self, instrument_key: str) -> _CacheEntry | None:
        with self._cache_lock:
            entry = self._cache.get(instrument_key)
            if entry is None:
                return None
            if self.clock() - entry.stored_at >= self.ttl_seconds:
                self._cache.pop(instrument_key, None)
                return None
            return entry

    def _write_cache(self, instrument_key: str, entry: _CacheEntry) -> None:
        with self._cache_lock:
            self._cache[instrument_key] = entry

    def _lock_for(self, instrument_key: str) -> threading.Lock:
        with self._locks_lock:
            lock = self._locks.get(instrument_key)
            if lock is None:
                lock = threading.Lock()
                self._locks[instrument_key] = lock
            return lock

    # ---------- public API ----------

    def get_quote(self, ticker: str, settings: Settings) -> dict[str, Any]:
        """Return the live quote payload for ``ticker``.

        Raises:
            ValueError: ticker is empty or not mapped to an instrument key.
            UpstoxAuthError: token missing or rejected (never cached).
            RuntimeError: Upstox request/response failure (never cached).
        """
        normalized = (ticker or "").strip().upper()
        instrument_key = resolve_instrument_key(normalized)

        entry = self._read_cache(instrument_key)
        if entry is None:
            # Only one thread per instrument may talk to Upstox. Other threads
            # wait here, then observe the fresh cache entry written below.
            with self._lock_for(instrument_key):
                entry = self._read_cache(instrument_key)
                if entry is None:
                    provider = UpstoxProvider(settings.upstox_access_token)
                    raw = provider.fetch_live_price(normalized)
                    entry = _CacheEntry(
                        instrument_key=raw["instrument_key"],
                        last_price=float(raw["last_price"]),
                        previous_close=raw.get("previous_close"),
                        fetched_at=self.now_fn(),
                        stored_at=self.clock(),
                    )
                    self._write_cache(instrument_key, entry)

        return self._to_response(normalized, entry)

    def _to_response(self, ticker: str, entry: _CacheEntry) -> dict[str, Any]:
        previous_close = entry.previous_close
        change: float | None = None
        change_percent: float | None = None
        if previous_close is not None and previous_close > 0:
            change = round(entry.last_price - previous_close, 6)
            change_percent = round((change / previous_close) * 100, 6)

        return {
            "ticker": ticker,
            "ltp": entry.last_price,
            "previous_close": previous_close,
            "change": change,
            "change_percent": change_percent,
            # LTP v3 has no quote timestamp; this is the instant the quote was
            # observed, which also makes cached responses auditable.
            "timestamp_utc": entry.fetched_at.astimezone(UTC),
            "timestamp_ist": entry.fetched_at.astimezone(IST),
            "source": "upstox",
            "market_open": is_nse_market_open(self.now_fn()),
            "currency": "INR",
        }
