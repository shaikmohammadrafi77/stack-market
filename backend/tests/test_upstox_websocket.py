"""WebSocket feed decoding, reconnection, fan-out and route tests.

Everything here is offline: fake WebSocket connections and fake stream
managers are used, and no Upstox credentials are required.
"""

from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace

import pytest

import app.api.routes as routes
import app.services.providers.upstox_websocket as ws_module
from app.core.config import Settings
from app.main import app
from app.services.providers.upstox_proto import MarketDataFeedV3_pb2 as feed_pb2
from app.services.providers.upstox_provider import UpstoxAuthError
from app.services.providers.upstox_websocket import (
    INSTRUMENT_KEYS,
    UpstoxWebSocketClient,
    decode_feed_message,
    decode_market_data_message,
)
from app.services.upstox_stream_manager import UpstoxStreamManager


def _ltpc(ltp: float = 100.5, cp: float = 99.0, ltt: int = 1_700_000_000_000, ltq: int = 5):
    return feed_pb2.LTPC(ltp=ltp, cp=cp, ltt=ltt, ltq=ltq)


def _frame(ltp: float = 100.5, *, kind: int = feed_pb2.live_feed) -> bytes:
    return feed_pb2.FeedResponse(
        type=kind,
        feeds={
            INSTRUMENT_KEYS[1]: feed_pb2.Feed(ltpc=_ltpc(ltp=ltp)),
        },
        currentTs=1_700_000_000_000,
    ).SerializeToString()


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------


def test_decode_ltpc_tick_is_normalized() -> None:
    message = decode_feed_message(_frame(), now_ms=1_700_000_000_500)

    assert message.kind == "live_feed"
    assert message.current_ts_ms == 1_700_000_000_000
    assert len(message.ticks) == 1
    tick = message.ticks[0]
    assert tick["ticker"] == "RELIANCE.NS"
    assert tick["last_price"] == pytest.approx(100.5)
    assert tick["previous_close"] == pytest.approx(99.0)
    assert tick["last_traded_quantity"] == 5
    assert tick["tick_age_ms"] == 500
    assert tick["clock_skew_ms"] == 500
    assert tick["source"] == "upstox_websocket"

    # A local clock behind the exchange is reported honestly, not hidden.
    behind = decode_feed_message(_frame(), now_ms=1_699_999_999_500).ticks[0]
    assert behind["clock_skew_ms"] == -500
    assert behind["tick_age_ms"] == 0


def test_decode_full_feed_market_and_index() -> None:
    market = feed_pb2.FeedResponse(
        type=feed_pb2.initial_feed,
        feeds={
            INSTRUMENT_KEYS[1]: feed_pb2.Feed(
                fullFeed=feed_pb2.FullFeed(
                    marketFF=feed_pb2.MarketFullFeed(ltpc=_ltpc(ltp=101.0))
                )
            ),
            INSTRUMENT_KEYS[0]: feed_pb2.Feed(
                fullFeed=feed_pb2.FullFeed(
                    indexFF=feed_pb2.IndexFullFeed(ltpc=_ltpc(ltp=25000.0))
                )
            ),
        },
    ).SerializeToString()

    ticks = decode_market_data_message(market)

    by_ticker = {tick["ticker"]: tick for tick in ticks}
    assert by_ticker["RELIANCE.NS"]["last_price"] == pytest.approx(101.0)
    assert by_ticker["^NSEI"]["last_price"] == pytest.approx(25000.0)


def test_decode_first_level_with_greeks() -> None:
    raw = feed_pb2.FeedResponse(
        type=feed_pb2.live_feed,
        feeds={
            INSTRUMENT_KEYS[2]: feed_pb2.Feed(
                firstLevelWithGreeks=feed_pb2.FirstLevelWithGreeks(ltpc=_ltpc(ltp=42.0))
            )
        },
    ).SerializeToString()

    ticks = decode_market_data_message(raw)

    assert [tick["ticker"] for tick in ticks] == ["TCS.NS"]
    assert ticks[0]["last_price"] == pytest.approx(42.0)


def test_decode_drops_unknown_and_invalid_prices() -> None:
    raw = feed_pb2.FeedResponse(
        type=feed_pb2.live_feed,
        feeds={
            "UNKNOWN|KEY": feed_pb2.Feed(ltpc=_ltpc(ltp=10.0)),
            INSTRUMENT_KEYS[1]: feed_pb2.Feed(ltpc=_ltpc(ltp=0.0)),
        },
    ).SerializeToString()

    assert decode_market_data_message(raw) == []


def test_decode_market_info_status() -> None:
    raw = feed_pb2.FeedResponse(
        type=feed_pb2.market_info,
        marketInfo=feed_pb2.MarketInfo(
            segmentStatus={
                "NSE_EQ": feed_pb2.NORMAL_OPEN,
                "NSE_INDEX": feed_pb2.NORMAL_CLOSE,
            }
        ),
    ).SerializeToString()

    message = decode_feed_message(raw)

    assert message.kind == "market_info"
    assert message.market_status == {"NSE_EQ": "normal_open", "NSE_INDEX": "normal_close"}


# ---------------------------------------------------------------------------
# Subscription handling
# ---------------------------------------------------------------------------


def test_subscription_dedupes_instrument_keys() -> None:
    client = UpstoxWebSocketClient(
        "dummy-token", instrument_keys=[INSTRUMENT_KEYS[0], INSTRUMENT_KEYS[1], INSTRUMENT_KEYS[0]]
    )

    payload = json.loads(client._subscription_payload())

    assert payload["method"] == "sub"
    assert payload["data"]["mode"] == "ltpc"
    assert payload["data"]["instrumentKeys"] == [INSTRUMENT_KEYS[0], INSTRUMENT_KEYS[1]]
    assert len(payload["data"]["instrumentKeys"]) == len(set(payload["data"]["instrumentKeys"]))


# ---------------------------------------------------------------------------
# Reconnection / authentication
# ---------------------------------------------------------------------------


class _FakeSocket:
    def __init__(self, frames: list[bytes]):
        self._frames = frames
        self.sent: list[bytes] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, payload: bytes) -> None:
        self.sent.append(payload)

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for frame in self._frames:
            yield frame


def test_reconnects_with_exponential_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(ws_module.asyncio, "sleep", fake_sleep)
    attempts = {"n": 0}
    socket = _FakeSocket([_frame()])

    def connect(*args, **kwargs):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise ConnectionError("temporary failure")
        return socket

    async def scenario():
        client = UpstoxWebSocketClient(
            "dummy-token",
            reconnect_delay=2.0,
            max_reconnect_delay=5.0,
            authorize=lambda: "wss://example.invalid/feed",
            connect=connect,
        )
        ticks: list[dict] = []

        def on_tick(tick):
            ticks.append(tick)
            client.stop()

        await asyncio.wait_for(client.run(on_tick), timeout=2)
        return client, ticks

    client, ticks = asyncio.run(scenario())

    assert attempts["n"] == 3
    assert delays == [2.0, 4.0]
    assert client.reconnect_count == 2
    assert client.connection_count == 1
    assert len(ticks) == 1


def test_authorization_failure_stops_reconnecting(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = {"n": 0}

    def connect(*args, **kwargs):
        attempts["n"] += 1
        return _FakeSocket([])

    def authorize():
        raise UpstoxAuthError("rejected")

    async def scenario():
        client = UpstoxWebSocketClient(
            "dummy-token", authorize=authorize, connect=connect
        )
        await asyncio.wait_for(client.run(lambda tick: None), timeout=2)
        return client

    client = asyncio.run(scenario())

    assert client.auth_failed is True
    assert attempts["n"] == 0


def test_handshake_401_stops_reconnecting() -> None:
    attempts = {"n": 0}

    class HandshakeError(Exception):
        response = SimpleNamespace(status_code=401)

    def connect(*args, **kwargs):
        attempts["n"] += 1
        raise HandshakeError("unauthorized")

    async def scenario():
        client = UpstoxWebSocketClient(
            "dummy-token", authorize=lambda: "wss://example.invalid/feed", connect=connect
        )
        await asyncio.wait_for(client.run(lambda tick: None), timeout=2)
        return client

    client = asyncio.run(scenario())

    assert client.auth_failed is True
    assert attempts["n"] == 1


def test_handshake_403_retries_with_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(ws_module.asyncio, "sleep", fake_sleep)

    class Handshake403(Exception):
        response = SimpleNamespace(status_code=403)

    attempts = {"n": 0}

    def connect(*args, **kwargs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise Handshake403("forbidden")
        return _FakeSocket([_frame()])

    async def scenario():
        client = UpstoxWebSocketClient(
            "dummy-token",
            reconnect_delay=2.0,
            authorize=lambda: "wss://example.invalid/feed",
            connect=connect,
        )

        def on_tick(tick):
            client.stop()

        await asyncio.wait_for(client.run(on_tick), timeout=2)
        return client

    client = asyncio.run(scenario())

    assert attempts["n"] == 2
    assert delays == [2.0]
    assert client.auth_failed is False


# ---------------------------------------------------------------------------
# Stream manager fan-out / stale handling
# ---------------------------------------------------------------------------


class _IdleClient:
    def __init__(self, *args, **kwargs):
        self.stopped = False
        self.connected = False

    async def run(self, on_tick, on_status):
        self.on_tick = on_tick
        self.on_status = on_status
        await asyncio.Event().wait()

    def stop(self) -> None:
        self.stopped = True

    def status(self) -> dict:
        return {
            "connected": self.connected,
            "reconnect_count": 0,
            "connection_count": 1,
            "last_message_at": None,
        }


def _manager_settings(**overrides) -> Settings:
    values = dict(
        DATA_SOURCE="upstox",
        UPSTOX_ACCESS_TOKEN="dummy-token",
        UPSTOX_WS_ENABLED=True,
        DATABASE_URL="sqlite:///:memory:",
    )
    values.update(overrides)
    return Settings(**values)


def test_manager_broadcasts_to_multiple_clients_once() -> None:
    async def scenario():
        manager = UpstoxStreamManager(_manager_settings(), client_factory=_IdleClient)
        first = manager.subscribe()
        second = manager.subscribe()
        tick = {
            "ticker": "RELIANCE.NS",
            "last_price": 100.0,
            "previous_close": 99.0,
            "received_at_ms": int(__import__("time").time() * 1000),
            "last_traded_time_ms": int(__import__("time").time() * 1000),
        }

        await manager.publish(tick)

        envelope_first = first.get_nowait()
        envelope_second = second.get_nowait()
        manager.unsubscribe(first)
        manager.unsubscribe(second)
        status = manager.status()
        return envelope_first, envelope_second, status

    first, second, status = asyncio.run(scenario())

    assert first["type"] == second["type"] == "tick"
    assert first["tick"]["ticker"] == "RELIANCE.NS"
    assert status["ticks_received"] == 1
    assert status["connected_clients"] == 0
    assert status["stale"] is False


def test_manager_marks_stale_until_a_tick_arrives() -> None:
    async def scenario():
        manager = UpstoxStreamManager(_manager_settings(), client_factory=_IdleClient)
        before = manager.status()["stale"]
        now_ms = int(__import__("time").time() * 1000)
        await manager.publish(
            {
                "ticker": "^NSEI",
                "last_price": 25000.0,
                "received_at_ms": now_ms,
                "last_traded_time_ms": now_ms,
            }
        )
        after = manager.status()["stale"]
        return before, after

    before, after = asyncio.run(scenario())

    assert before is True
    assert after is False


def test_manager_reports_disabled_without_token() -> None:
    manager = UpstoxStreamManager(
        _manager_settings(UPSTOX_ACCESS_TOKEN=""), client_factory=_IdleClient
    )

    assert manager.enabled is False
    assert manager.status()["configured"] is False


# ---------------------------------------------------------------------------
# WebSocket route (fake manager, no upstream connection)
# ---------------------------------------------------------------------------


class _FakeManager:
    def __init__(self, *, enabled: bool = True):
        self.enabled = enabled
        self.settings = None
        self.queue: asyncio.Queue = asyncio.Queue()
        self.started = 0
        self.unsubscribed = 0
        self.unsubscribed_event = threading.Event()

    async def start(self) -> None:
        self.started += 1

    def subscribe(self) -> asyncio.Queue:
        return self.queue

    def unsubscribe(self, queue) -> None:
        self.unsubscribed += 1
        self.unsubscribed_event.set()

    async def stop_if_idle(self) -> None:
        return None

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "connected": True,
            "subscribed_tickers": ["^NSEI"],
            "market_open": True,
        }


def test_ws_route_streams_status_and_tick(client) -> None:
    manager = _FakeManager()
    manager.queue.put_nowait({"type": "tick", "tick": {"ticker": "^NSEI", "last_price": 1.0}})
    app.dependency_overrides[routes.get_stream_manager] = lambda: manager
    try:
        with client.websocket_connect("/api/ws/live") as websocket:
            status = websocket.receive_json()
            tick = websocket.receive_json()
    finally:
        app.dependency_overrides.pop(routes.get_stream_manager, None)

    assert status["type"] == "status"
    assert tick["type"] == "tick"
    assert manager.started == 1
    assert manager.unsubscribed_event.wait(2), "subscriber was not cleaned up on disconnect"
    assert manager.unsubscribed == 1


def test_ws_route_reports_disabled_stream(client) -> None:
    manager = _FakeManager(enabled=False)
    app.dependency_overrides[routes.get_stream_manager] = lambda: manager
    try:
        with client.websocket_connect("/api/ws/live") as websocket:
            message = websocket.receive_json()
    finally:
        app.dependency_overrides.pop(routes.get_stream_manager, None)

    assert message["type"] == "error"
    assert message["code"] == "stream_disabled"
