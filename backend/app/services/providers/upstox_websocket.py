"""Upstox V3 WebSocket market-data client.

Uses a backend-only Upstox access token (Analytics Token or OAuth token).
No order placement or account trading operations are supported.

The client owns exactly one upstream connection at a time and delivers
normalized ticks to a callback. Reconnects use exponential backoff.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import requests
import websockets

from app.services.providers.upstox_proto import MarketDataFeedV3_pb2 as feed_pb2
from app.services.providers.upstox_provider import (
    TICKER_TO_INSTRUMENT_KEY,
    UpstoxAuthError,
)

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://api.upstox.com/v3/feed/market-data-feed/authorize"

INSTRUMENT_TO_TICKER: dict[str, str] = {
    instrument_key: ticker for ticker, instrument_key in TICKER_TO_INSTRUMENT_KEY.items()
}

INSTRUMENT_KEYS: list[str] = list(TICKER_TO_INSTRUMENT_KEY.values())

# The initial subscription set requested by the dashboard stream.
DEFAULT_STREAM_TICKERS: tuple[str, ...] = ("^NSEI", "RELIANCE.NS", "TCS.NS", "INFY.NS")


def _iso_utc(ms: int) -> str | None:
    if ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat()


@dataclass(frozen=True)
class FeedMessage:
    """One decoded Upstox V3 feed frame."""

    kind: str  # initial_feed | live_feed | market_info | unknown
    ticks: list[dict[str, Any]] = field(default_factory=list)
    current_ts_ms: int | None = None
    market_status: dict[str, str] = field(default_factory=dict)
    received_at: str = ""
    received_at_ms: int = 0


def _ltpc_from_feed(instrument_feed: Any) -> Any | None:
    feed_type = instrument_feed.WhichOneof("FeedUnion")
    if feed_type == "ltpc":
        return instrument_feed.ltpc
    if feed_type == "fullFeed":
        full_feed = instrument_feed.fullFeed
        full_type = full_feed.WhichOneof("FullFeedUnion")
        if full_type == "marketFF":
            return full_feed.marketFF.ltpc
        if full_type == "indexFF":
            return full_feed.indexFF.ltpc
        return None
    if feed_type == "firstLevelWithGreeks":
        return instrument_feed.firstLevelWithGreeks.ltpc
    return None


def decode_feed_message(
    raw: bytes,
    *,
    instrument_to_ticker: dict[str, str] | None = None,
    now_ms: int | None = None,
) -> FeedMessage:
    """Decode one binary Upstox V3 Protobuf frame.

    Unknown instruments and non-finite/non-positive prices are dropped rather
    than fabricated. No access token is present in the feed payload.
    """

    response = feed_pb2.FeedResponse()
    response.ParseFromString(raw)

    received_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    received_at = datetime.fromtimestamp(received_ms / 1000, tz=UTC).isoformat()
    mapping = instrument_to_ticker if instrument_to_ticker is not None else INSTRUMENT_TO_TICKER

    kind = "unknown"
    if response.type in feed_pb2.Type.values():
        kind = feed_pb2.Type.Name(response.type).lower()

    market_status: dict[str, str] = {}
    for segment, status in response.marketInfo.segmentStatus.items():
        try:
            market_status[segment] = feed_pb2.MarketStatus.Name(status).lower()
        except ValueError:
            market_status[segment] = str(status)

    ticks: list[dict[str, Any]] = []
    for instrument_key, instrument_feed in response.feeds.items():
        ticker = mapping.get(instrument_key)
        if ticker is None:
            continue

        ltpc = _ltpc_from_feed(instrument_feed)
        if ltpc is None:
            continue

        last_price = float(ltpc.ltp)
        if not math.isfinite(last_price) or last_price <= 0:
            continue

        ltt_ms = int(ltpc.ltt)
        previous_close = float(ltpc.cp)
        clock_skew_ms = received_ms - ltt_ms if ltt_ms > 0 else None
        ticks.append(
            {
                "ticker": ticker,
                "instrument_key": instrument_key,
                "last_price": last_price,
                "previous_close": previous_close if math.isfinite(previous_close) else None,
                "last_traded_time": _iso_utc(ltt_ms),
                "last_traded_time_ms": ltt_ms,
                "last_traded_quantity": int(ltpc.ltq),
                "received_at": received_at,
                "received_at_ms": received_ms,
                "tick_age_ms": max(0, clock_skew_ms) if clock_skew_ms is not None else None,
                "clock_skew_ms": clock_skew_ms,
                "source": "upstox_websocket",
            }
        )

    return FeedMessage(
        kind=kind,
        ticks=ticks,
        current_ts_ms=int(response.currentTs) or None,
        market_status=market_status,
        received_at=received_at,
        received_at_ms=received_ms,
    )


def decode_market_data_message(raw: bytes) -> list[dict[str, Any]]:
    """Decode one binary frame into normalized ticks (backwards-compatible helper)."""

    return decode_feed_message(raw).ticks


def _dedupe(keys: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for key in keys:
        if key and key not in seen:
            seen.add(key)
            ordered.append(key)
    return ordered


class UpstoxWebSocketClient:
    """One reconnecting Upstox V3 market-data connection."""

    def __init__(
        self,
        access_token: str | None,
        *,
        instrument_keys: list[str] | None = None,
        reconnect_delay: float = 2.0,
        max_reconnect_delay: float = 30.0,
        authorize: Callable[[], str] | None = None,
        connect: Callable[..., Any] | None = None,
    ) -> None:
        token = (access_token or "").strip()
        if not token:
            raise UpstoxAuthError(
                "Upstox access token is missing. "
                "Configure UPSTOX_ACCESS_TOKEN in the project root .env."
            )

        self._access_token = token
        self._reconnect_delay = max(1.0, reconnect_delay)
        self._max_reconnect_delay = max(self._reconnect_delay, max_reconnect_delay)
        self._authorize_override = authorize
        self._connect = connect or websockets.connect

        self.instrument_keys: list[str] = _dedupe(
            list(instrument_keys) if instrument_keys is not None else list(INSTRUMENT_KEYS)
        )
        self.instrument_to_ticker: dict[str, str] = {
            key: INSTRUMENT_TO_TICKER[key]
            for key in self.instrument_keys
            if key in INSTRUMENT_TO_TICKER
        }

        self._running = False
        self.connected = False
        self.auth_failed = False
        self.connection_count = 0
        self.reconnect_count = 0
        self.messages_received = 0
        self.ticks_received = 0
        self.last_message_at: str | None = None
        self.last_tick_at: str | None = None
        self.last_error: str | None = None
        self.market_status: dict[str, str] = {}

    # -- connection --------------------------------------------------------
    def _authorize(self) -> str:
        """Get a fresh, one-time-use WebSocket authorization URL."""
        if self._authorize_override is not None:
            return self._authorize_override()

        response = requests.get(
            AUTHORIZE_URL,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {self._access_token}",
            },
            timeout=15,
        )

        if response.status_code in (401, 403):
            raise UpstoxAuthError(
                "Upstox rejected the configured token for WebSocket authorization "
                f"(HTTP {response.status_code}). Check UPSTOX_ACCESS_TOKEN in the "
                "project root .env."
            )
        if response.status_code == 429:
            raise RuntimeError("Upstox WebSocket authorization was rate limited (HTTP 429).")

        response.raise_for_status()
        body = response.json()
        redirect_uri = body.get("data", {}).get("authorized_redirect_uri")
        if not redirect_uri:
            raise RuntimeError(
                "Upstox authorization response did not contain authorized_redirect_uri."
            )
        return redirect_uri

    def _subscription_payload(self) -> bytes:
        return json.dumps(
            {
                "guid": str(uuid.uuid4()),
                "method": "sub",
                "data": {
                    "mode": "ltpc",
                    "instrumentKeys": self.instrument_keys,
                },
            }
        ).encode("utf-8")

    async def run(
        self,
        on_tick: Callable[[dict[str, Any]], Any | Awaitable[Any]],
        on_status: Callable[[dict[str, Any]], Any | Awaitable[Any]] | None = None,
    ) -> None:
        """Connect, subscribe, decode and deliver ticks with reconnects."""
        self._running = True
        delay = self._reconnect_delay

        while self._running:
            try:
                redirect_uri = await asyncio.to_thread(self._authorize)

                async with self._connect(
                    redirect_uri,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10,
                    max_size=2**20,
                ) as websocket:
                    self.connected = True
                    self.auth_failed = False
                    self.last_error = None
                    self.connection_count += 1
                    delay = self._reconnect_delay
                    await self._notify(on_status)

                    await websocket.send(self._subscription_payload())
                    logger.info(
                        "Upstox WebSocket connected; subscribed to %d instrument(s).",
                        len(self.instrument_keys),
                    )

                    async for message in websocket:
                        if not self._running:
                            break
                        if not isinstance(message, (bytes, bytearray)):
                            continue
                        frame = decode_feed_message(
                            bytes(message),
                            instrument_to_ticker=self.instrument_to_ticker,
                        )
                        self.messages_received += 1
                        self.last_message_at = frame.received_at
                        if frame.market_status:
                            self.market_status = frame.market_status
                        for tick in frame.ticks:
                            self.ticks_received += 1
                            self.last_tick_at = tick["received_at"]
                            result = on_tick(tick)
                            if inspect.isawaitable(result):
                                await result

            except asyncio.CancelledError:
                raise
            except UpstoxAuthError:
                self.auth_failed = True
                self.last_error = "authentication_failed"
                logger.warning(
                    "Upstox WebSocket authentication failed; reconnect paused. "
                    "Update UPSTOX_ACCESS_TOKEN in the project root .env."
                )
                await self._notify(on_status)
                break
            except Exception as exc:  # noqa: BLE001
                # Never log the authorization URL or the access token.
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                if status_code == 401:
                    self.auth_failed = True
                    self.last_error = "authentication_failed"
                    logger.warning(
                        "Upstox WebSocket handshake was rejected (HTTP 401); reconnect paused. "
                        "Update UPSTOX_ACCESS_TOKEN in the project root .env."
                    )
                    await self._notify(on_status)
                    break
                if status_code == 403:
                    # Observed to be transient (connection limit / rapid reconnects),
                    # so keep retrying with backoff rather than pausing forever.
                    self.last_error = "handshake_403"
                else:
                    self.last_error = type(exc).__name__
                self.reconnect_count += 1
                logger.warning(
                    "Upstox WebSocket connection failed (%s). Retrying in %.1f seconds.",
                    self.last_error,
                    delay,
                )
                await self._notify(on_status)

            finally:
                self.connected = False

            if self._running:
                await asyncio.sleep(delay)
                delay = min(delay * 2, self._max_reconnect_delay)

    async def _notify(self, on_status: Callable[[dict[str, Any]], Any] | None) -> None:
        if on_status is None:
            return
        result = on_status(self.status())
        if inspect.isawaitable(result):
            await result

    def status(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "auth_failed": self.auth_failed,
            "connection_count": self.connection_count,
            "reconnect_count": self.reconnect_count,
            "messages_received": self.messages_received,
            "ticks_received": self.ticks_received,
            "last_message_at": self.last_message_at,
            "last_tick_at": self.last_tick_at,
            "last_error": self.last_error,
            "market_status": dict(self.market_status),
            "instrument_count": len(self.instrument_keys),
        }

    def stop(self) -> None:
        """Ask the reconnect loop to stop."""
        self._running = False
