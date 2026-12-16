from __future__ import annotations

import json

from app.services.metrics_service import load_metrics


def test_load_metrics_missing(tmp_path) -> None:
    assert load_metrics(str(tmp_path / "missing.json")) is None


def test_load_metrics_valid(tmp_path) -> None:
    p = tmp_path / "metrics.json"
    p.write_text(json.dumps({"average": {"mae": 1.0}}), encoding="utf-8")
    data = load_metrics(str(p))
    assert data["average"]["mae"] == 1.0


def test_load_metrics_invalid_json(tmp_path) -> None:
    p = tmp_path / "metrics.json"
    p.write_text("{not-json", encoding="utf-8")
    assert load_metrics(str(p)) is None


def test_load_metrics_non_dict(tmp_path) -> None:
    p = tmp_path / "metrics.json"
    p.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    assert load_metrics(str(p)) is None
