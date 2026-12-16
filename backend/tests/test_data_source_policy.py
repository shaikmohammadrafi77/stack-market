from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import pytest

from app.core.config import Settings
from app.services.prediction_service import PredictionService


class _DummyModel:
    model_name = "local-model"
    feature_columns = ["return_1", "sma_12", "sma_36", "ema_12", "rsi_14"]

    def predict(self, X):
        return [1.0]


def _ensure_repo_root_on_path() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))


def _settings(**overrides):
    base = dict(
        APP_ENV="development",
        DATA_SOURCE="auto",
        YF_TIMEOUT_SECONDS=5,
        PRICE_CACHE_TTL_SECONDS=300,
        DATABASE_URL="sqlite:///:memory:",
        S3_BUCKET="stockmarket01",
        USE_S3_MODEL=False,
        MODEL_LOCAL_PATH="ml/artifacts/model.joblib",
    )
    base.update(overrides)
    return Settings(**base)


def _df(rows: int = 3):
    close = [100.0 + i for i in range(rows)]
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=rows, freq="5min", tz="UTC"),
            "open": [c - 0.1 for c in close],
            "high": [c + 0.2 for c in close],
            "low": [c - 0.2 for c in close],
            "close": close,
            "volume": [1000 + i for i in range(rows)],
        }
    )


def test_fetch_recent_prices_allows_fallback_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATA_SOURCE", "auto")
    svc = PredictionService(_settings(APP_ENV="development", DATA_SOURCE="auto"))
    import ml.src.ingest as ingest

    called = {}

    def fake_download(**kwargs):
        called.update(kwargs)
        df = _df()
        df.attrs["source"] = "yahoo_chart_api_fallback"
        df.attrs["source_note"] = "dev fallback"
        return df

    monkeypatch.setattr(ingest, "download_ohlcv", fake_download)
    out = svc._fetch_recent_prices("AAPL")
    assert len(out) == 3
    assert called["allow_fallback"] is True
    assert svc.last_data_source == "yahoo_chart_api_fallback"


def test_fetch_recent_prices_blocks_fallback_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    # Explicitly prove environment policy via env + settings.
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATA_SOURCE", "auto")
    svc = PredictionService(_settings(APP_ENV="production", DATA_SOURCE="auto"))
    print(f"TEST_APP_ENV={os.environ.get('APP_ENV')}")
    print(f"TEST_SETTINGS_APP_ENV={svc.settings.app_env}")
    print(f"TEST_SETTINGS_FALLBACK_ALLOWED={svc.settings.fallback_allowed}")
    import ml.src.ingest as ingest

    def fake_download(**kwargs):
        # Simulate policy enforcement in shared ingest
        if not kwargs.get("allow_fallback", False):
            raise ValueError(
                "Yahoo chart fallback is disabled when APP_ENV=production (fallback allowed only in development). yfinance error: boom"
            )
        return _df()

    monkeypatch.setattr(ingest, "download_ohlcv", fake_download)
    with pytest.raises(ValueError, match="fallback is disabled") as exc:
        svc._fetch_recent_prices("AAPL")
    print(f"TEST_ERROR={exc.value}")


def test_predict_route_returns_503_outside_development_and_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real route proof: APP_ENV=production => 503 and prediction service fetch is never called."""
    _ensure_repo_root_on_path()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATA_SOURCE", "auto")
    # ensure DB uses sqlite memory for test
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")

    from fastapi.testclient import TestClient

    import app.api.routes as routes
    from app.core.config import get_settings
    from app.main import app

    get_settings.cache_clear()
    routes._prediction_service = None
    client = TestClient(app)

    called = {"fetch": 0}

    def fake_fetch(self, ticker: str):
        called["fetch"] += 1
        return _df(rows=80)

    # even if service existed, route must block before calling predict/fetch
    monkeypatch.setattr(PredictionService, "_fetch_recent_prices", fake_fetch)

    print(f"TEST_ROUTE_APP_ENV={os.environ.get('APP_ENV')}")
    resp = client.get("/api/predict", params={"ticker": "AAPL"})
    print(f"TEST_ROUTE_STATUS={resp.status_code}")
    print(f"TEST_ROUTE_BODY={resp.text}")
    assert resp.status_code == 503
    body = resp.json()
    assert body["detail"] == "Predictions are development-only: no production data source is configured."
    assert called["fetch"] == 0


def test_predict_route_returns_200_in_development_with_mocked_data(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATA_SOURCE", "auto")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")

    from fastapi.testclient import TestClient

    import app.api.routes as routes
    from app.core.config import get_settings
    from app.main import app

    get_settings.cache_clear()
    routes._prediction_service = None
    client = TestClient(app)

    df = _df(rows=80)
    df.attrs["source"] = "mock_source"
    df.attrs["source_note"] = "mocked"

    def fake_fetch(self, ticker: str):
        self.last_data_source = "mock_source"
        self.last_data_source_note = "mocked"
        return df

    monkeypatch.setattr(PredictionService, "_fetch_recent_prices", fake_fetch)
    resp = client.get("/api/predict", params={"ticker": "AAPL"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["model_source"] in {"trained_artifact", "naive_fallback"}
    assert body["data_source"] == "mock_source"
    assert body["validated"] is False
    assert "confidence_low" not in body
    assert "model_artifact_path" not in body


def test_fetch_recent_prices_missing_ingest_module_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    svc = PredictionService(_settings(APP_ENV="development"))
    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "ml.src.ingest":
            raise ImportError("boom")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    # Ensure repo_root is not on sys.path so line 130 (sys.path.insert) is exercised,
    # and make fallback import path fail.
    repo_root = str(Path(__file__).resolve().parents[2])
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != repo_root])
    monkeypatch.setattr(Path, "exists", lambda self: False)
    with pytest.raises(RuntimeError, match="Shared ML ingest module"):
        svc._fetch_recent_prices("AAPL")


def test_predict_missing_close_column_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    svc = PredictionService(_settings(APP_ENV="development"))
    monkeypatch.setattr(svc, "_fetch_recent_prices", lambda ticker: pd.DataFrame({"open": [1, 2, 3]}))
    with pytest.raises(ValueError, match="missing 'close'"):
        svc.predict("AAPL")


def test_predict_empty_features_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    svc = PredictionService(_settings(APP_ENV="development"))
    # force feature builder to return empty to hit the specific branch;
    # provide 1-row df so pct_change fallback also becomes empty.
    import app.services.prediction_service as ps

    monkeypatch.setattr(svc, "_fetch_recent_prices", lambda ticker: _df(rows=1))
    monkeypatch.setattr(ps, "build_features", lambda raw: pd.DataFrame())
    with pytest.raises(ValueError, match="Not enough recent data"):
        svc.predict("AAPL")


def test_predict_uses_fallback_feature_columns_when_model_columns_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    svc = PredictionService(_settings(APP_ENV="development"))
    df = _df(rows=80)
    df.attrs["source"] = "yahoo_chart_api_fallback"
    df.attrs["source_note"] = "dev fallback"

    def fake_fetch(ticker: str):
        svc.last_data_source = "yahoo_chart_api_fallback"
        svc.last_data_source_note = "dev fallback"
        return df

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch)

    class ModelWeirdCols:
        model_name = "weird-cols"
        feature_columns = ["nope1", "nope2"]  # none present

        def predict(self, X):
            assert X.shape[1] >= 1
            return [222.2]

    svc.model = ModelWeirdCols()
    svc.model_name = "weird-cols"
    svc.model_source = "trained_artifact"

    result = svc.predict("AAPL")
    assert result["predicted_close"] == 222.2
    assert result["model_source"] == "trained_artifact"
    assert result["data_source"] == "yahoo_chart_api_fallback"


def test_predict_normalizes_naive_timestamp_and_recent_prices(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    svc = PredictionService(_settings(APP_ENV="development"))
    df = _df(rows=80)
    # force a row to hit the 'else' timestamp branch (non-Timestamp, non-datetime)
    df["timestamp"] = df["timestamp"].astype(object)
    df.loc[df.index[-1], "timestamp"] = "not-a-timestamp"
    # also cover datetime/tz-naive branch (line 215/219)
    df.loc[df.index[-2], "timestamp"] = pd.Timestamp("2026-01-01 00:00:00").to_pydatetime().replace(tzinfo=None)
    df.attrs["source"] = "mock_source"
    df.attrs["source_note"] = "mock"

    def fake_fetch(ticker: str):
        svc.last_data_source = "mock_source"
        svc.last_data_source_note = "mock"
        return df

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch)
    svc.model = None
    svc.model_source = "naive_fallback"
    svc.model_name = "naive-last-close"
    result = svc.predict("AAPL")
    assert result["data_source"] == "mock_source"
    assert len(result["recent_prices"]) == 24
    # last row used "not-a-timestamp" -> should have been normalized to a datetime
    assert result["recent_prices"][-1]["timestamp"] is not None


def test_load_model_s3_download_failure_falls_back(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    # S3 download fails -> warning + fallback to naive (covers S3 exception branch)
    monkeypatch.setenv("APP_ENV", "development")
    def fake_client(*args, **kwargs):
        raise RuntimeError("no aws")

    monkeypatch.setitem(sys.modules, "boto3", type("B", (), {"client": staticmethod(fake_client)})())
    svc = PredictionService(_settings(APP_ENV="development", USE_S3_MODEL=True, MODEL_LOCAL_PATH=str(tmp_path / "missing.joblib")))
    assert svc.model is None
    assert svc.model_source == "naive_fallback"


def test_load_model_s3_download_success_then_loads(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Covers S3 download success path (download_file called) then local load path.
    monkeypatch.setenv("APP_ENV", "development")
    import joblib

    target = tmp_path / "downloaded.joblib"

    class FakeS3:
        def download_file(self, bucket, key, filename):
            joblib.dump(_DummyModel(), filename)

    monkeypatch.setitem(sys.modules, "boto3", type("B", (), {"client": staticmethod(lambda *a, **k: FakeS3())})())
    svc = PredictionService(
        _settings(
            APP_ENV="development",
            USE_S3_MODEL=True,
            S3_BUCKET="stockmarket01",
            S3_MODEL_PREFIX="models/stock-predictor",
            MODEL_LOCAL_PATH=str(target),
        )
    )
    assert svc.model is not None
    assert svc.model_source == "trained_artifact"
    assert svc.model_name == "local-model"
