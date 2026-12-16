from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest
import requests

from app.core.config import Settings
from app.services.prediction_service import PredictionService
from app.services.providers import upstox_provider as up
from app.services.providers.upstox_provider import (
    TICKER_TO_INSTRUMENT_KEY,
    UpstoxProvider,
    resolve_instrument_key,
)


def _ensure_repo_root_on_path() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))


def _settings(**overrides):
    base = dict(
        APP_ENV="test",
        DATABASE_URL="sqlite:///:memory:",
        S3_BUCKET="stockmarket01",
        USE_S3_MODEL=False,
        MODEL_LOCAL_PATH="ml/artifacts/model.joblib",
    )
    base.update(overrides)
    return Settings(**base)


class _FakeResponse:
    """Minimal stand-in for requests.Response (no network)."""

    def __init__(self, status_code: int = 200, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def _candles_payload() -> dict:
    # Upstox returns candles newest-first, with IST (+05:30) timestamps.
    return {
        "status": "success",
        "data": {
            "candles": [
                ["2026-01-02T09:25:00+05:30", 101.5, 102.5, 101.0, 102.0, 1400, 0],
                ["2026-01-02T09:20:00+05:30", 101.0, 102.0, 100.5, 101.5, 1200, 0],
                ["2026-01-02T09:15:00+05:30", 100.0, 101.0, 99.5, 100.5, 1000, 0],
            ]
        },
    }


def _price_df(rows: int = 80) -> pd.DataFrame:
    close = [100 + i * 0.1 for i in range(rows)]
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01 09:30:00+00:00", periods=rows, freq="5min"),
            "open": [c - 0.05 for c in close],
            "high": [c + 0.2 for c in close],
            "low": [c - 0.2 for c in close],
            "close": close,
            "volume": [1000 + i for i in range(rows)],
        }
    )


def test_ticker_mapping_covers_nse_and_nifty() -> None:
    assert resolve_instrument_key("RELIANCE.NS") == "NSE_EQ|INE002A01018"
    assert resolve_instrument_key("tcs.ns") == "NSE_EQ|INE467B01029"
    assert resolve_instrument_key("RELIANCE") == TICKER_TO_INSTRUMENT_KEY["RELIANCE.NS"]
    assert resolve_instrument_key("^nsei") == "NSE_INDEX|Nifty 50"
    # Mapping lives in exactly one dict so it is easy to extend.
    assert TICKER_TO_INSTRUMENT_KEY["^NSEI"] == "NSE_INDEX|Nifty 50"


def test_fetch_5m_candles_returns_expected_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    urls: list[str] = []

    def fake_get(url, *args, **kwargs):
        urls.append(url)
        return _FakeResponse(200, _candles_payload())

    monkeypatch.setattr(up.requests, "get", fake_get)

    df = UpstoxProvider("test-token").fetch_5m_candles("RELIANCE.NS")

    assert list(df.columns) == ["timestamp", "open", "high", "low", "close", "volume"]
    assert df.shape == (3, 6)
    assert list(df.index) == [0, 1, 2]
    assert str(df["timestamp"].dtype) == "datetime64[ns, UTC]"
    assert df["timestamp"].is_monotonic_increasing
    # 09:15 IST -> 03:45 UTC
    assert df.iloc[0]["timestamp"] == pd.Timestamp("2026-01-02T03:45:00Z")
    assert df.attrs["source"] == "upstox"
    assert "Upstox" in df.attrs["source_note"]
    assert df.attrs["currency"] == "INR"
    # Instrument keys must be URL-encoded in the request path.
    assert any("%7C" in url for url in urls)
    assert any("/v3/historical-candle/NSE_EQ%7CINE002A01018/minutes/5/" in url for url in urls)


def test_fetch_5m_candles_raises_on_empty_response(monkeypatch: pytest.MonkeyPatch) -> None:
    empty = {"status": "success", "data": {"candles": []}}

    monkeypatch.setattr(up.requests, "get", lambda *a, **k: _FakeResponse(200, empty))

    with pytest.raises(ValueError, match="No 5-minute candles returned by Upstox"):
        UpstoxProvider("test-token").fetch_5m_candles("RELIANCE.NS")


def test_unknown_ticker_raises_value_error() -> None:
    with pytest.raises(ValueError, match="not mapped to an Upstox instrument key"):
        resolve_instrument_key("AAPL")
    with pytest.raises(ValueError, match="not mapped to an Upstox instrument key"):
        UpstoxProvider("test-token").fetch_5m_candles("AAPL")


def test_missing_access_token_raises_clear_error() -> None:
    with pytest.raises(ValueError, match="access token is not configured"):
        UpstoxProvider("")


def test_network_error_is_retried_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    def flaky_get(url, *args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise requests.ConnectionError("temporary failure")
        return _FakeResponse(200, _candles_payload())

    monkeypatch.setattr(up.requests, "get", flaky_get)

    df = UpstoxProvider("test-token").fetch_5m_candles("^NSEI")

    assert not df.empty
    assert calls["count"] >= 2


def test_401_error_does_not_leak_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(up.requests, "get", lambda *a, **k: _FakeResponse(401, {"status": "error"}))

    with pytest.raises(ValueError, match="HTTP 401") as exc_info:
        UpstoxProvider("super-secret-token").fetch_5m_candles("RELIANCE.NS")

    assert "super-secret-token" not in str(exc_info.value)


def test_data_source_upstox_uses_provider_and_bypasses_ingest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ensure_repo_root_on_path()
    svc = PredictionService(
        _settings(APP_ENV="development", DATA_SOURCE="upstox", UPSTOX_ACCESS_TOKEN="dummy-token")
    )

    framed = _price_df(rows=80)
    framed.attrs["source"] = "upstox"
    framed.attrs["source_note"] = "Upstox test note"
    framed.attrs["currency"] = "INR"

    monkeypatch.setattr(UpstoxProvider, "fetch_5m_candles", lambda self, ticker, **kwargs: framed)

    import ml.src.ingest as ingest

    def fail_if_called(**kwargs):
        raise AssertionError("shared ingest must not be used when DATA_SOURCE=upstox")

    monkeypatch.setattr(ingest, "download_ohlcv", fail_if_called)

    out = svc._fetch_recent_prices("RELIANCE.NS")

    assert out is framed
    assert svc.last_data_source == "upstox"
    assert svc.last_currency == "INR"
    assert svc.last_data_source_note == "Upstox test note"


def test_data_source_auto_does_not_use_upstox(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    svc = PredictionService(_settings(APP_ENV="development", DATA_SOURCE="auto"))

    monkeypatch.setattr(
        UpstoxProvider,
        "fetch_5m_candles",
        lambda self, ticker, **kwargs: (_ for _ in ()).throw(
            AssertionError("upstox provider must not be used in auto mode")
        ),
    )

    import ml.src.ingest as ingest

    raw = _price_df(rows=3)
    raw.attrs["source"] = "yfinance.download"
    raw.attrs["source_note"] = "mocked yfinance"
    monkeypatch.setattr(ingest, "download_ohlcv", lambda **kwargs: raw)

    out = svc._fetch_recent_prices("AAPL")

    assert len(out) == 3
    assert svc.last_data_source == "yfinance.download"


def test_upstox_is_a_valid_data_source_setting() -> None:
    settings = _settings(DATA_SOURCE="Upstox")
    assert settings.data_source == "upstox"

    with pytest.raises(ValueError, match="DATA_SOURCE must be one of"):
        _settings(DATA_SOURCE="not-a-source")
