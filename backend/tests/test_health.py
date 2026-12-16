from __future__ import annotations

from fastapi.testclient import TestClient


def test_root(client: TestClient) -> None:
    res = client.get("/")
    assert res.status_code == 200
    body = res.json()
    assert body["message"] == "Stock Predictor API"
    assert body["health"] == "/api/health"
    assert body["metrics"] == "/metrics"


def test_health_alias(client: TestClient) -> None:
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_api_health(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["s3_bucket"] == "stockmarket01"
    assert "time_utc" in body
    assert "database_configured" in body


def test_health_db_ok(client: TestClient) -> None:
    res = client.get("/api/health/db")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.json()["database"] == "connected"


def test_health_s3_mocked(client: TestClient, monkeypatch) -> None:
    from app.services.s3_service import S3Service

    monkeypatch.setattr(S3Service, "ping", lambda self: {"ok": True, "bucket": "stockmarket01", "region": "ap-south-1"})

    res = client.get("/api/health/s3")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["bucket"] == "stockmarket01"


def test_health_s3_error_shape(client: TestClient, monkeypatch) -> None:
    from app.services.s3_service import S3Service

    monkeypatch.setattr(
        S3Service,
        "ping",
        lambda self: {"ok": False, "bucket": "stockmarket01", "region": "ap-south-1", "error": "denied"},
    )

    res = client.get("/api/health/s3")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is False
    assert body["error"] == "denied"
