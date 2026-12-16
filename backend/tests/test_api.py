from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.core.config import get_settings
from app.main import app
from app.services.db_models import PredictionRecord


class _FakePredictionService:
    def __init__(self, result: dict | None = None, error: Exception | None = None):
        self._result = result
        self._error = error

    def predict(self, ticker: str) -> dict:
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return {**self._result, "ticker": ticker}


def _fake_result(ticker: str = "AAPL") -> dict:
    return {
        "ticker": ticker,
        "horizon_minutes": 60,
        "last_close": 100.0,
        "predicted_close": 101.2,
        "predicted_change_pct": 1.2,
        "model_name": "naive-last-close",
        "model_source": "naive_fallback",
        "data_source": "mock_source",
        "data_source_note": "mocked",
        "recent_prices": [{"timestamp": datetime(2026, 1, 1, tzinfo=UTC), "close": 100.0}],
        "generated_at": datetime(2026, 1, 1, tzinfo=UTC),
        "disclaimer": "test disclaimer",
    }


def test_health_ok(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["env"] == "development"
    assert "time_utc" in body
    assert body["database_configured"] is True


def test_predict_success_mocked_service(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    fake = _FakePredictionService(result=_fake_result("AAPL"))
    app.dependency_overrides[routes.get_prediction_service] = lambda: fake
    try:
        r = client.get("/api/predict", params={"ticker": "AAPL"})
        assert r.status_code == 200
        body = r.json()
        assert body["ticker"] == "AAPL"
        assert body["predicted_close"] == 101.2
        assert body["model_name"] == "naive-last-close"
        assert body["model_source"] == "naive_fallback"
        assert body["data_source"] == "mock_source"
        assert body["validated"] is False
        assert "confidence_low" not in body
        assert "model_artifact_path" not in body
        assert len(body["recent_prices"]) == 1
    finally:
        app.dependency_overrides.pop(routes.get_prediction_service, None)


def test_predict_invalid_ticker_returns_400(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    fake = _FakePredictionService(error=ValueError("No recent price data returned for ticker 'BADTICKER'"))
    app.dependency_overrides[routes.get_prediction_service] = lambda: fake
    try:
        r = client.get("/api/predict", params={"ticker": "BADTICKER"})
        assert r.status_code == 400
        body = r.json()
        assert body["error"] == "http_error"
        assert "BADTICKER" in body["detail"]
    finally:
        app.dependency_overrides.pop(routes.get_prediction_service, None)


def test_predict_internal_error_returns_500(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    fake = _FakePredictionService(error=RuntimeError("boom"))
    app.dependency_overrides[routes.get_prediction_service] = lambda: fake
    try:
        r = client.get("/api/predict", params={"ticker": "AAPL"})
        assert r.status_code == 500
        body = r.json()
        assert body["error"] == "http_error"
        assert body["detail"] == "Prediction failed"
    finally:
        app.dependency_overrides.pop(routes.get_prediction_service, None)


def test_model_metrics_missing_returns_available_false(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    r = client.get("/api/model-metrics")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] in (True, False)
    assert body["source_path"].endswith("ml/artifacts/metrics.json")


def test_history_empty(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    r = client.get("/api/history")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 0
    assert body["items"] == []


def test_predict_persists_history_record(client: TestClient, test_db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    fake = _FakePredictionService(
        result={
            **_fake_result("MSFT"),
            "last_close": 200.0,
            "predicted_close": 202.0,
            "predicted_change_pct": 1.0,
        }
    )
    app.dependency_overrides[routes.get_prediction_service] = lambda: fake
    try:
        r = client.get("/api/predict", params={"ticker": "MSFT"})
        assert r.status_code == 200
        assert r.json()["validated"] is False
    finally:
        app.dependency_overrides.pop(routes.get_prediction_service, None)

    rows = test_db_session.query(PredictionRecord).all()
    assert len(rows) == 1
    assert rows[0].ticker == "MSFT"
    assert rows[0].predicted_close == 202.0

    r2 = client.get("/api/history", params={"ticker": "MSFT"})
    assert r2.status_code == 200
    body = r2.json()
    assert body["count"] == 1
    assert body["items"][0]["ticker"] == "MSFT"


@pytest.mark.parametrize("valid_ticker", ["RELIANCE.NS", "RELIANCE.BO", "^NSEI", "^BSESN"])
def test_predict_accepts_indian_tickers(client: TestClient, monkeypatch: pytest.MonkeyPatch, valid_ticker: str):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    fake = _FakePredictionService(result=_fake_result(valid_ticker))
    app.dependency_overrides[routes.get_prediction_service] = lambda: fake
    try:
        r = client.get("/api/predict", params={"ticker": valid_ticker})
        assert r.status_code == 200
        assert r.json()["ticker"] == valid_ticker
    finally:
        app.dependency_overrides.pop(routes.get_prediction_service, None)


@pytest.mark.parametrize("bad_ticker", ["AAPL$1", "RELIANCE-NS", "AAPL;DROP", "^", "."])
def test_predict_rejects_invalid_ticker_chars(client: TestClient, monkeypatch: pytest.MonkeyPatch, bad_ticker: str):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    r = client.get("/api/predict", params={"ticker": bad_ticker})
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "http_error"
    assert "Invalid ticker" in body["detail"]
