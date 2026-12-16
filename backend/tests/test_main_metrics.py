from __future__ import annotations

from fastapi.testclient import TestClient


def test_metrics_endpoint_exposes_prometheus_text(client: TestClient) -> None:
    # generate some traffic
    client.get("/api/health")
    res = client.get("/metrics")
    assert res.status_code == 200
    assert "text/plain" in res.headers["content-type"]
    body = res.text
    assert "app_up 1" in body
    assert "http_requests_total" in body
    assert "http_request_duration_ms_count" in body
    assert "/api/health" in body


def test_metrics_counts_404(client: TestClient) -> None:
    res = client.get("/nope")
    assert res.status_code == 404
    metrics = client.get("/metrics").text
    assert 'status="404"' in metrics
