"""Tests for GET /api/live/{ticker}.

All Upstox calls are mocked: no network, no real credentials. Time is injected
through ``routes.live_price_service.now_fn`` / ``.clock`` so market-hours and
cache boundaries are deterministic.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta, timezone

import pytest
import requests

import app.api.routes as routes
import app.services.providers.upstox_provider as upstox_module
from app.core.config import Settings, get_settings
from app.main import app
from app.services.live_price_service import is_nse_market_open

IST = timezone(timedelta(hours=5, minutes=30))
# Wednesday 2026-12-16 10:00 IST -> NSE open.
OPEN_INSTANT = datetime(2026, 12, 16, 10, 0, tzinfo=IST)
TOKEN = "test-token-not-a-real-secret"


class _FakeResponse:
    """Minimal requests.Response stand-in (no network)."""

    def __init__(self, status_code: int = 200, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def _ltp_payload(
    last_price: float = 1450.5, previous_close: float | None = 1438.0
) -> dict:
    """Shape verified against Upstox LTP Quotes V3 docs."""
    return {
        "status": "success",
        "data": {
            "NSE_EQ:RELIANCE": {
                "last_price": last_price,
                "instrument_token": "NSE_EQ|INE002A01018",
                "ltq": 10,
                "volume": 123456,
                "cp": previous_close,
            }
        },
    }


def _settings(**overrides) -> Settings:
    values = dict(
        APP_ENV="development",
        DATA_SOURCE="upstox",
        UPSTOX_ACCESS_TOKEN=TOKEN,
        DATABASE_URL="sqlite:///:memory:",
        S3_BUCKET="stockmarket01",
        USE_S3_MODEL=False,
        MODEL_LOCAL_PATH="ml/artifacts/model.joblib",
    )
    values.update(overrides)
    return Settings(**values)


def _use_settings(settings: Settings) -> None:
    app.dependency_overrides[get_settings] = lambda: settings


def _mock_upstox(
    monkeypatch: pytest.MonkeyPatch,
    *,
    status_code: int = 200,
    payload: dict | None = None,
    calls: list[int] | None = None,
):
    def fake_get(*args, **kwargs):
        if calls is not None:
            calls.append(1)
        return _FakeResponse(status_code, payload if payload is not None else _ltp_payload())

    monkeypatch.setattr(upstox_module.requests, "get", fake_get)


@pytest.fixture()
def live_service():
    """Reset the module-level live service and pin the clock."""
    service = routes.live_price_service
    service.reset()
    service.now_fn = lambda: OPEN_INSTANT
    service.clock = lambda: 0.0
    yield service
    service.reset()
    service.now_fn = lambda: datetime.now(UTC)
    service.clock = time.monotonic
    app.dependency_overrides.pop(get_settings, None)


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ---------------------------------------------------------------------------
# Success path
# ---------------------------------------------------------------------------


def test_successful_live_price_response(client, monkeypatch, live_service) -> None:
    _mock_upstox(monkeypatch)
    _use_settings(_settings())

    resp = client.get("/api/live/RELIANCE.NS")

    assert resp.status_code == 200
    body = resp.json()
    assert body["ticker"] == "RELIANCE.NS"
    assert body["ltp"] == pytest.approx(1450.5)
    assert body["previous_close"] == pytest.approx(1438.0)
    assert body["change"] == pytest.approx(12.5)
    assert body["change_percent"] == pytest.approx(12.5 / 1438.0 * 100.0, rel=1e-6)
    assert body["source"] == "upstox"
    assert body["market_open"] is True
    assert body["currency"] == "INR"

    utc = _parse(body["timestamp_utc"])
    ist = _parse(body["timestamp_ist"])
    assert utc.utcoffset() == timedelta(0)
    assert ist.utcoffset() == timedelta(hours=5, minutes=30)
    assert utc.astimezone(IST) == OPEN_INSTANT
    assert ist == OPEN_INSTANT


def test_bare_nse_symbol_is_normalised(client, monkeypatch, live_service) -> None:
    _mock_upstox(monkeypatch)
    _use_settings(_settings())

    resp = client.get("/api/live/reliance")

    assert resp.status_code == 200
    # Response echoes the requested ticker; the mapping resolves RELIANCE -> RELIANCE.NS.
    assert resp.json()["ticker"] == "RELIANCE"
    assert resp.json()["ltp"] == pytest.approx(1450.5)


# ---------------------------------------------------------------------------
# 2-second cache
# ---------------------------------------------------------------------------


def test_second_request_within_two_seconds_uses_cache(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    _mock_upstox(monkeypatch, calls=calls)
    _use_settings(_settings())

    first = client.get("/api/live/RELIANCE.NS")
    second = client.get("/api/live/RELIANCE.NS")

    assert first.status_code == second.status_code == 200
    assert len(calls) == 1
    assert first.json()["ltp"] == second.json()["ltp"]


def test_repeated_requests_do_not_call_upstox(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    _mock_upstox(monkeypatch, calls=calls)
    _use_settings(_settings())

    for _ in range(5):
        assert client.get("/api/live/RELIANCE.NS").status_code == 200

    assert len(calls) == 1


def test_cache_is_per_ticker(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    _mock_upstox(monkeypatch, calls=calls)
    _use_settings(_settings())

    assert client.get("/api/live/RELIANCE.NS").status_code == 200
    assert client.get("/api/live/RELIANCE.NS").status_code == 200
    assert client.get("/api/live/TCS.NS").status_code == 200

    # One request for RELIANCE and one for TCS.
    assert len(calls) == 2


def test_cache_entry_expires_after_two_seconds(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    _mock_upstox(monkeypatch, calls=calls)
    _use_settings(_settings())

    clock = {"now": 0.0}
    live_service.clock = lambda: clock["now"]

    assert client.get("/api/live/RELIANCE.NS").status_code == 200
    assert client.get("/api/live/RELIANCE.NS").status_code == 200
    assert len(calls) == 1

    clock["now"] = 2.0  # cache TTL is 2 seconds -> expired
    assert client.get("/api/live/RELIANCE.NS").status_code == 200
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# Authentication errors
# ---------------------------------------------------------------------------


def test_missing_token_returns_401(client, monkeypatch, live_service) -> None:
    calls: list[int] = []

    def fail_get(*args, **kwargs):
        calls.append(1)
        raise AssertionError("Upstox must not be called without a token")

    monkeypatch.setattr(upstox_module.requests, "get", fail_get)
    _use_settings(_settings(UPSTOX_ACCESS_TOKEN=""))

    resp = client.get("/api/live/RELIANCE.NS")

    assert resp.status_code == 401
    detail = resp.json()["detail"]
    assert "UPSTOX_ACCESS_TOKEN" in detail
    assert "upstox_login" not in detail
    assert calls == []


def test_expired_token_returns_401_and_is_not_cached(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    payload = {
        "status": "error",
        "errors": [
            {
                "error_code": "UDAPI100050",
                "message": "Invalid token used to access API",
                "property_path": None,
                "invalid_value": None,
            }
        ],
    }
    _mock_upstox(monkeypatch, status_code=401, payload=payload, calls=calls)
    _use_settings(_settings())

    first = client.get("/api/live/RELIANCE.NS")
    second = client.get("/api/live/RELIANCE.NS")

    assert first.status_code == second.status_code == 401
    detail = first.json()["detail"]
    assert "UPSTOX_ACCESS_TOKEN" in detail
    assert "upstox_login" not in detail
    # Auth failures are never cached: the second call hits Upstox again.
    assert len(calls) == 2


def test_authentication_error_points_to_root_env(client, monkeypatch, live_service) -> None:
    _mock_upstox(monkeypatch, status_code=401, payload={"status": "error", "errors": []})
    _use_settings(_settings())

    detail = client.get("/api/live/RELIANCE.NS").json()["detail"]

    assert detail == routes.LIVE_AUTH_ERROR
    assert "UPSTOX_ACCESS_TOKEN" in detail
    assert "project root .env" in detail
    assert "upstox_login" not in detail


def test_authentication_token_is_never_exposed(client, monkeypatch, live_service) -> None:
    secret_token = "super-secret-token-that-must-not-leak"
    _mock_upstox(monkeypatch)
    _use_settings(_settings(UPSTOX_ACCESS_TOKEN=secret_token))

    ok = client.get("/api/live/RELIANCE.NS")
    assert ok.status_code == 200
    assert secret_token not in ok.text
    assert "authorization" not in {key.lower() for key in ok.headers}

    # Drop the cached success so the second call must talk to Upstox again.
    live_service.reset()
    _mock_upstox(monkeypatch, status_code=401, payload={"status": "error", "errors": []})
    denied = client.get("/api/live/RELIANCE.NS")
    assert denied.status_code == 401
    assert secret_token not in denied.text
    assert "authorization" not in {key.lower() for key in denied.headers}


# ---------------------------------------------------------------------------
# Market hours (Asia/Kolkata)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 12, 16, 9, 14, tzinfo=IST), False),  # before open
        (datetime(2026, 12, 16, 15, 31, tzinfo=IST), False),  # after close
        (datetime(2026, 12, 19, 11, 0, tzinfo=IST), False),  # Saturday
        (datetime(2026, 12, 20, 11, 0, tzinfo=IST), False),  # Sunday
        (datetime(2026, 12, 16, 10, 0, tzinfo=IST), True),  # mid-session
        (datetime(2026, 12, 16, 9, 15, tzinfo=IST), True),  # exact open
        (datetime(2026, 12, 16, 15, 30, tzinfo=IST), False),  # exact close
    ],
)
def test_market_open_helper(moment: datetime, expected: bool) -> None:
    assert is_nse_market_open(moment) is expected


def test_market_open_helper_converts_utc() -> None:
    # 04:45 UTC == 10:15 IST on a Wednesday.
    assert is_nse_market_open(datetime(2026, 12, 16, 4, 45, tzinfo=UTC)) is True


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 12, 16, 9, 14, tzinfo=IST), False),
        (datetime(2026, 12, 16, 15, 31, tzinfo=IST), False),
        (datetime(2026, 12, 19, 11, 0, tzinfo=IST), False),
        (datetime(2026, 12, 16, 10, 0, tzinfo=IST), True),
    ],
)
def test_market_closed_still_returns_latest_quote(
    client, monkeypatch, live_service, moment: datetime, expected: bool
) -> None:
    _mock_upstox(monkeypatch)
    _use_settings(_settings())
    live_service.now_fn = lambda: moment

    resp = client.get("/api/live/RELIANCE.NS")

    assert resp.status_code == 200
    body = resp.json()
    assert body["market_open"] is expected
    # A closed market still serves the latest available quote, unchanged.
    assert body["ltp"] == pytest.approx(1450.5)


# ---------------------------------------------------------------------------
# Data-source gate, invalid tickers, upstream failures
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("source", ["yfinance", "yahoo_chart"])
def test_non_upstox_data_source_returns_400(
    client, monkeypatch, live_service, source: str
) -> None:
    def fail_get(*args, **kwargs):
        raise AssertionError("Upstox must not be called when DATA_SOURCE is not upstox or auto")

    monkeypatch.setattr(upstox_module.requests, "get", fail_get)
    _use_settings(_settings(DATA_SOURCE=source))

    resp = client.get("/api/live/RELIANCE.NS")

    assert resp.status_code == 400
    assert (
        resp.json()["detail"]
        == "Live price polling is available only when DATA_SOURCE is upstox or auto."
    )


def test_auto_data_source_uses_upstox(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    _mock_upstox(monkeypatch, calls=calls)
    _use_settings(_settings(DATA_SOURCE="auto"))

    resp = client.get("/api/live/RELIANCE.NS")

    assert resp.status_code == 200
    assert resp.json()["ltp"] == pytest.approx(1450.5)
    assert len(calls) == 1


def test_auto_data_source_without_token_returns_clear_401(
    client, monkeypatch, live_service
) -> None:
    def fail_get(*args, **kwargs):
        raise AssertionError("Upstox must not be called without a token")

    monkeypatch.setattr(upstox_module.requests, "get", fail_get)
    _use_settings(_settings(DATA_SOURCE="auto", UPSTOX_ACCESS_TOKEN=""))

    resp = client.get("/api/live/RELIANCE.NS")

    assert resp.status_code == 401
    assert resp.json()["detail"] == routes.LIVE_AUTH_ERROR
    assert "UPSTOX_ACCESS_TOKEN" in resp.json()["detail"]


def test_invalid_ticker_returns_400(client, monkeypatch, live_service) -> None:
    def fail_get(*args, **kwargs):
        raise AssertionError("Upstox must not be called for an unmapped ticker")

    monkeypatch.setattr(upstox_module.requests, "get", fail_get)
    _use_settings(_settings())

    resp = client.get("/api/live/AAPL")

    assert resp.status_code == 400
    assert "not mapped to an Upstox instrument key" in resp.json()["detail"]


def test_upstox_failure_returns_502_and_is_not_cached(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    _mock_upstox(monkeypatch, status_code=500, payload={}, calls=calls)
    _use_settings(_settings())

    first = client.get("/api/live/RELIANCE.NS")
    second = client.get("/api/live/RELIANCE.NS")

    assert first.status_code == 502
    assert second.status_code == 502
    assert first.json()["detail"] == "Live price unavailable: Upstox API request failed."
    # Provider retries once per request; failures are never cached, so the
    # second request performs its own attempts.
    assert len(calls) == 4


def test_invalid_upstream_payload_returns_502_and_is_not_cached(
    client, monkeypatch, live_service
) -> None:
    calls: list[int] = []
    _mock_upstox(monkeypatch, payload={"status": "success", "data": {}}, calls=calls)
    _use_settings(_settings())

    assert client.get("/api/live/RELIANCE.NS").status_code == 502
    assert client.get("/api/live/RELIANCE.NS").status_code == 502
    assert len(calls) == 2


def test_zero_last_price_is_rejected_and_not_cached(client, monkeypatch, live_service) -> None:
    calls: list[int] = []
    # A zero LTP is treated as an invalid quote: it must never be displayed.
    _mock_upstox(monkeypatch, payload=_ltp_payload(last_price=0.0), calls=calls)
    _use_settings(_settings())

    first = client.get("/api/live/RELIANCE.NS")
    second = client.get("/api/live/RELIANCE.NS")

    assert first.status_code == second.status_code == 502
    assert len(calls) == 2


def test_concurrent_requests_share_one_upstream_call(monkeypatch, live_service) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    calls: list[int] = []
    lock = threading.Lock()

    def slow_get(*args, **kwargs):
        with lock:
            calls.append(1)
        time.sleep(0.05)  # widen the race window for the other threads
        return _FakeResponse(200, _ltp_payload())

    monkeypatch.setattr(upstox_module.requests, "get", slow_get)
    settings = _settings()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda _: live_service.get_quote("RELIANCE.NS", settings), range(4))
        )

    # Per-instrument locking deduplicates the cache misses into one request.
    assert len(calls) == 1
    assert all(result["ltp"] == pytest.approx(1450.5) for result in results)

