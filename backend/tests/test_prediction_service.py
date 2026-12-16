from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from app.core.config import Settings
from app.services.prediction_service import PredictionService


def _ensure_repo_root_on_path() -> None:
    import sys

    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))


class _DummyModel:
    model_name = "local-model"
    feature_columns = ["return_1", "sma_12", "sma_36", "ema_12", "rsi_14"]

    def predict(self, X):
        return [1.0]


def _settings(**overrides):
    base = dict(
        APP_ENV="test",
        DATABASE_URL="sqlite:///:memory:",
        S3_BUCKET="stockmarket01",
        S3_MODEL_PREFIX="models/stock-predictor",
        USE_S3_MODEL=False,
        MODEL_LOCAL_PATH="ml/artifacts/model.joblib",
        AWS_REGION="ap-south-1",
    )
    base.update(overrides)
    return Settings(**base)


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


def test_predict_naive_fallback_when_no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = PredictionService(_settings())
    df = _price_df()
    df.attrs["source"] = "yahoo_chart_api_fallback"
    df.attrs["source_note"] = "dev fallback"

    def fake_fetch(ticker: str):
        svc.last_data_source = "yahoo_chart_api_fallback"
        svc.last_data_source_note = "dev fallback"
        return df

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch)

    result = svc.predict("AAPL")

    assert result["ticker"] == "AAPL"
    assert result["horizon_minutes"] == 60
    assert "naive" in result["model_name"]
    assert result["model_source"] == "naive_fallback"
    assert result["data_source"] == "yahoo_chart_api_fallback"
    assert len(result["recent_prices"]) == 24
    first_bar = result["recent_prices"][0]
    assert set(["timestamp", "open", "high", "low", "close", "volume"]).issubset(first_bar.keys())
    assert first_bar["open"] is not None
    assert first_bar["high"] >= first_bar["low"]
    assert first_bar["volume"] is not None
    assert "disclaimer" in result
    assert "confidence_low" not in result
    assert "model_artifact_path" not in result


def test_predict_uses_model_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = PredictionService(_settings())

    class FakeModel:
        model_name = "fake-model"
        feature_columns = ["return_1", "sma_12", "sma_36", "ema_12", "rsi_14"]

        def predict(self, X):
            return [123.45]

    svc.model = FakeModel()
    svc.model_name = "fake-model"
    svc.model_source = "trained_artifact"
    svc.model_artifact_path = "ml/artifacts/model.joblib"
    df = _price_df()

    def fake_fetch(ticker: str):
        svc.last_data_source = "yfinance.download"
        svc.last_data_source_note = "ok"
        return df

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch)

    result = svc.predict("msft")
    assert result["ticker"] == "MSFT"
    assert result["predicted_close"] == 123.45
    assert result["model_name"] == "fake-model"
    assert result["model_source"] == "trained_artifact"
    assert result["data_source"] == "yfinance.download"
    assert "model_artifact_path" not in result


def test_predict_raises_when_no_data(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = PredictionService(_settings())
    monkeypatch.setattr(svc, "_fetch_recent_prices", lambda ticker: pd.DataFrame())
    with pytest.raises(ValueError):
        svc.predict("AAPL")


def test_predict_raises_when_missing_close(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = PredictionService(_settings())
    monkeypatch.setattr(svc, "_fetch_recent_prices", lambda ticker: pd.DataFrame({"open": [1, 2, 3]}))
    with pytest.raises(ValueError, match="missing 'close'"):
        svc.predict("AAPL")


def test_fetch_recent_prices_uses_shared_ingest(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    svc = PredictionService(_settings())
    raw = pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=3, freq="5min", tz="UTC"),
            "open": [1, 2, 3],
            "high": [2, 3, 4],
            "low": [0.5, 1.5, 2.5],
            "close": [1.5, 2.5, 3.5],
            "volume": [10, 20, 30],
        }
    )
    raw.attrs["source"] = "yahoo_chart_api_fallback"
    raw.attrs["source_note"] = "fallback"
    import ml.src.ingest as ingest

    monkeypatch.setattr(ingest, "download_ohlcv", lambda **kwargs: raw)

    out = svc._fetch_recent_prices("AAPL")
    assert "timestamp" in out.columns
    assert "close" in out.columns
    assert len(out) == 3
    assert svc.last_data_source == "yahoo_chart_api_fallback"


def test_fetch_recent_prices_raises_on_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    svc = PredictionService(_settings())
    import ml.src.ingest as ingest

    monkeypatch.setattr(ingest, "download_ohlcv", lambda **kwargs: pd.DataFrame())
    with pytest.raises(ValueError):
        svc._fetch_recent_prices("AAPL")


def test_load_model_from_local_joblib(tmp_path) -> None:
    import joblib

    model_path = tmp_path / "model.joblib"
    joblib.dump(_DummyModel(), model_path)
    svc = PredictionService(_settings(MODEL_LOCAL_PATH=str(model_path)))
    assert svc.model is not None
    assert svc.model_name == "local-model"
    assert svc.model_source == "trained_artifact"
    assert svc.model_artifact_path == str(model_path)


def test_load_model_missing_uses_naive(tmp_path) -> None:
    missing = tmp_path / "nope.joblib"
    svc = PredictionService(_settings(MODEL_LOCAL_PATH=str(missing)))
    assert svc.model is None
    assert svc.model_source == "naive_fallback"
    assert svc.model_artifact_path == str(missing)


def test_predict_falls_back_when_model_inference_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = PredictionService(_settings())

    class BadModel:
        model_name = "bad-model"
        feature_columns = ["return_1"]

        def predict(self, X):
            raise RuntimeError("boom")

    svc.model = BadModel()
    svc.model_name = "bad-model"
    svc.model_source = "trained_artifact"
    df = _price_df()

    def fake_fetch(ticker: str):
        svc.last_data_source = "yahoo_chart_api_fallback"
        svc.last_data_source_note = "fallback"
        return df

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch)

    result = svc.predict("AAPL")
    assert "naive" in result["model_name"]
    assert result["model_source"] == "naive_fallback"


def test_predict_uses_default_feature_columns_when_model_has_none(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = PredictionService(_settings())

    class ModelNoCols:
        model_name = "no-cols"
        feature_columns = []

        def predict(self, X):
            assert X.shape[1] >= 1
            return [111.0]

    svc.model = ModelNoCols()
    svc.model_name = "no-cols"
    svc.model_source = "trained_artifact"
    df = _price_df()

    def fake_fetch(ticker: str):
        svc.last_data_source = "yahoo_chart_api_fallback"
        svc.last_data_source_note = "fallback"
        return df

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch)
    result = svc.predict("AAPL")
    assert result["predicted_close"] == 111.0
    assert result["model_source"] == "trained_artifact"


def test_candidate_model_paths_includes_repo_root() -> None:
    svc = PredictionService(_settings(MODEL_LOCAL_PATH="ml/artifacts/model.joblib"))
    paths = svc._candidate_model_paths()
    assert any(str(p).endswith(str(Path("ml/artifacts/model.joblib"))) for p in paths)
    assert any(p.is_absolute() for p in paths)


@pytest.mark.parametrize("ticker", ["reliance.ns", "RELIANCE.BO", "^nsei", "^BSESN"])
def test_predict_preserves_indian_tickers_for_ingest(monkeypatch: pytest.MonkeyPatch, ticker: str) -> None:
    svc = PredictionService(_settings())
    seen: list[str] = []
    df = _price_df()

    def fake_fetch(t: str):
        seen.append(t)
        svc.last_data_source = "yahoo_chart_api_fallback"
        svc.last_data_source_note = "ok"
        return df

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch)
    result = svc.predict(ticker)
    assert seen == [ticker.upper()]
    assert result["ticker"] == ticker.upper()


def test_fetch_recent_prices_empty_quote_raises_friendly_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    svc = PredictionService(_settings())
    import ml.src.ingest as ingest

    def fake_empty(**kwargs):
        raise RuntimeError("Yahoo chart API returned empty quote data")

    monkeypatch.setattr(ingest, "download_ohlcv", fake_empty)
    with pytest.raises(ValueError, match="No recent market data available"):
        svc._fetch_recent_prices("RELIANCE.NS")


def test_predict_propagates_currency_and_allows_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = PredictionService(_settings())
    df_inr = _price_df()
    df_inr.attrs["currency"] = "INR"

    def fake_fetch_inr(t: str):
        svc.last_data_source = "yahoo_chart_api_fallback"
        svc.last_data_source_note = "ok"
        svc.last_currency = "INR"
        return df_inr

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch_inr)
    res_inr = svc.predict("RELIANCE.NS")
    assert res_inr["currency"] == "INR"

    df_none = _price_df()

    def fake_fetch_none(t: str):
        svc.last_data_source = "mock"
        svc.last_data_source_note = "ok"
        svc.last_currency = None
        return df_none

    monkeypatch.setattr(svc, "_fetch_recent_prices", fake_fetch_none)
    res_none = svc.predict("AAPL")
    assert res_none["currency"] is None


def test_fetch_recent_prices_404_http_error_raises_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_repo_root_on_path()
    import requests
    import ml.src.ingest as ingest

    svc = PredictionService(_settings())
    resp = requests.Response()
    resp.status_code = 404

    def fake_404(**kwargs):
        raise requests.HTTPError("404 Client Error", response=resp)

    monkeypatch.setattr(ingest, "download_ohlcv", fake_404)
    with pytest.raises(ValueError, match="No market data found for ticker 'NOTREAL.NS'"):
        svc._fetch_recent_prices("NOTREAL.NS")
