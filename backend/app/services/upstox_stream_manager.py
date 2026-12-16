"""Manage one shared Upstox WebSocket feed and fan ticks out to browser clients.

Only one upstream connection is ever created per backend process, regardless
of how many browser tabs are connected. The REST endpoint remains available
as a fallback.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings
from app.services.live_price_service import is_nse_market_open
from app.services.market_data_quality import LatencyTracker, TickQualityMonitor
from app.services.providers.upstox_websocket import (
    DEFAULT_STREAM_TICKERS,
    UpstoxWebSocketClient,
)

STALE_AFTER_SECONDS = 15.0


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _now_ms() -> int:
    return int(time.time() * 1000)


class UpstoxStreamManager:
    """Own the upstream connection and fan out ticks to subscribers."""

    def __init__(
        self,
        settings: Settings,
        *,
        client_factory: Any | None = None,
        stream_tickers: tuple[str, ...] = DEFAULT_STREAM_TICKERS,
    ) -> None:
        self.settings = settings
        self.stream_tickers = tuple(stream_tickers)
        self._configured = bool(settings.upstox_access_token)
        self._enabled = bool(
            self._configured
            and settings.upstox_ws_enabled
            and (settings.data_source or "").strip().lower() in {"auto", "upstox"}
        )

        self.client: UpstoxWebSocketClient | None = None
        if self._enabled:
            from app.services.providers.upstox_websocket import (
                TICKER_TO_INSTRUMENT_KEY,
            )

            keys = [
                TICKER_TO_INSTRUMENT_KEY[ticker]
                for ticker in self.stream_tickers
                if ticker in TICKER_TO_INSTRUMENT_KEY
            ]
            factory = client_factory or UpstoxWebSocketClient
            self.client = factory(settings.upstox_access_token, instrument_keys=keys)

        self._task: asyncio.Task | None = None
        self._subscribers: set[asyncio.Queue] = set()
        self._latest: dict[str, dict[str, Any]] = {}
        self._ticks_received = 0
        self._ticks_rejected = 0
        self._started_at: str | None = None
        self._last_tick_at_ms: int | None = None
        self._status: dict[str, Any] = {}
        self.quality = TickQualityMonitor()
        self.latency = LatencyTracker()

    # -- lifecycle ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return self._enabled

    async def start(self) -> None:
        if not self._enabled or self.client is None:
            return
        if self._task and not self._task.done():
            return

        self._started_at = _now_iso()
        self._task = asyncio.create_task(
            self.client.run(self.publish, self._on_status),
            name="upstox-market-data-stream",
        )

    async def stop(self) -> None:
        if self.client is not None:
            self.client.stop()
        if self._task and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._task = None

    async def stop_if_idle(self) -> None:
        if not self._subscribers:
            await self.stop()

    # -- publishing --------------------------------------------------------
    async def _on_status(self, status: dict[str, Any]) -> None:
        self._status = status
        await self._broadcast({"type": "status", **self.status()})

    async def publish(self, tick: dict[str, Any]) -> None:
        ticker = str(tick.get("ticker") or "")
        if not ticker:
            return

        received_at_ms = int(tick.get("received_at_ms") or _now_ms())
        quality = self.quality.observe(tick, now_ms=received_at_ms)
        if not quality.get("accepted"):
            # Duplicates, out-of-order and invalid ticks never replace the
            # live price and are never rebroadcast as fresh data.
            self._ticks_rejected += 1
            return

        last_traded_ms = tick.get("last_traded_time_ms")
        clock_skew_ms = _now_ms() - int(last_traded_ms) if last_traded_ms else None
        if last_traded_ms:
            self.latency.record("exchange_to_backend", received_at_ms - int(last_traded_ms))
        processed_at_ms = _now_ms()
        self.latency.record("backend_processing", processed_at_ms - received_at_ms)

        tick = {
            **tick,
            "tick_age_ms": max(0, clock_skew_ms) if clock_skew_ms is not None else None,
            "clock_skew_ms": clock_skew_ms,
            "quality": quality,
        }
        self._latest[ticker] = tick
        self._ticks_received += 1
        self._last_tick_at_ms = received_at_ms

        envelope = {
            "type": "tick",
            "tick": tick,
            "market_open": is_nse_market_open(),
            "server_sent_at": _now_iso(),
            "server_sent_at_ms": _now_ms(),
        }
        await self._broadcast(envelope)

    async def _broadcast(self, envelope: dict[str, Any]) -> None:
        for queue in tuple(self._subscribers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(envelope)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers.add(queue)

        if self._latest:
            queue.put_nowait(
                {
                    "type": "snapshot",
                    "ticks": list(self._latest.values()),
                    "market_open": is_nse_market_open(),
                    "server_sent_at": _now_iso(),
                    "server_sent_at_ms": _now_ms(),
                }
            )
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    # -- diagnostics -------------------------------------------------------
    def status(self) -> dict[str, Any]:
        client_status = self.client.status() if self.client is not None else {}
        task_running = self._task is not None and not self._task.done()
        last_tick_age_ms = (
            max(0, _now_ms() - self._last_tick_at_ms)
            if self._last_tick_at_ms is not None
            else None
        )
        return {
            "enabled": self._enabled,
            "configured": self._configured,
            "task_running": task_running,
            "connected": bool(client_status.get("connected")),
            "auth_failed": bool(client_status.get("auth_failed")),
            "reconnect_count": int(client_status.get("reconnect_count") or 0),
            "connection_count": int(client_status.get("connection_count") or 0),
            "ticks_received": self._ticks_received,
            "ticks_rejected": self._ticks_rejected,
            "quality": self.quality.summary(),
            "latency": self.latency.summary(),
            "last_message_at": client_status.get("last_message_at"),
            "last_tick_at": (
                datetime.fromtimestamp(self._last_tick_at_ms / 1000, tz=UTC).isoformat()
                if self._last_tick_at_ms is not None
                else None
            ),
            "last_tick_age_ms": last_tick_age_ms,
            "stale": (
                last_tick_age_ms is None or last_tick_age_ms > STALE_AFTER_SECONDS * 1000
            ),
            "market_open": is_nse_market_open(),
            "market_status": client_status.get("market_status") or {},
            "last_error": client_status.get("last_error"),
            "connected_clients": len(self._subscribers),
            "subscribed_tickers": list(self.stream_tickers),
            "started_at": self._started_at,
            "source": "upstox_websocket",
        }
