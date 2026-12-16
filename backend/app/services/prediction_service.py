from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.config import Settings
from app.services.features import FEATURE_COLUMNS, build_features

logger = logging.getLogger(__name__)

_TICKER_PATTERN = re.compile(r"^[A-Z0-9.^]{1,15}$")
_EMPTY_DATA_MARKERS = (
    "empty quote",
    "no result",
    "no usable rows",
    "empty dataframe",
    "yahoo chart api error",
    "not found",
)


def validate_ticker(ticker: str) -> str:
    """Normalize and validate a stock/index ticker symbol.

    Accepts letters, digits, dots (.), and caret (^) up to 15 chars,
    requiring at least one alphanumeric character.
    """
    normalized = (ticker or "").strip().upper()
    if not normalized or len(normalized) > 15:
        raise ValueError("Ticker must be between 1 and 15 characters.")
    if not _TICKER_PATTERN.match(normalized):
        raise ValueError(
            f"Invalid ticker '{normalized}'. Only letters, digits, dots (.), and caret (^) are allowed."
        )
    if not any(ch.isalnum() for ch in normalized):
        raise ValueError(
            f"Invalid ticker '{normalized}'. Ticker must include at least one letter or digit."
        )
    return normalized


class PredictionService:
    """Loads a model artifact (local or S3) and produces a 1-hour-ahead prediction.

    For development this uses yfinance intraday data and a naive/linear fallback
    when a trained model artifact is not present. This keeps the API usable while
    the ML training pipeline is being built out.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model: Any | None = None
        self.model_name: str = "naive-last-close"
        self.model_source: str = "naive_fallback"  # "trained_artifact" | "naive_fallback"
        self.model_artifact_path: str | None = None
        self.last_data_source: str = "unknown"
        self.last_data_source_note: str = ""
        self.last_currency: str | None = None
        self._load_model()

    def _candidate_model_paths(self) -> list[Path]:
        """Return candidate paths for the local model artifact.

        Supports running from repo root or from backend/ (common for uvicorn).
        """
        configured = Path(self.settings.model_local_path)
        candidates: list[Path] = [configured]

        if not configured.is_absolute():
            # repo root relative to this file: backend/app/services/prediction_service.py
            # parents: [services, app, backend, <repo root>, ...]
            repo_root = Path(__file__).resolve().parents[3]
            candidates.append(repo_root / configured)
            # explicit fallback for the Milestone 1 artifact location
            candidates.append(repo_root / "ml" / "artifacts" / "model.joblib")
            # also handle cwd=backend/
            candidates.append(Path.cwd() / configured)
            candidates.append(Path.cwd().parent / configured)

        # De-duplicate while preserving order
        seen: set[str] = set()
        unique: list[Path] = []
        for p in candidates:
            key = str(p)
            if key not in seen:
                seen.add(key)
                unique.append(p)
        return unique

    def _resolve_local_model_path(self) -> Path | None:
        for p in self._candidate_model_paths():
            if p.exists():
                return p
        # Return the configured path (even if missing) for logging/debugging.
        return None

    def _load_model(self) -> None:
        local_path = self._resolve_local_model_path()
        configured_path = Path(self.settings.model_local_path)

        if self.settings.use_s3_model:
            # Download to the configured path location (or first candidate) so local load works next.
            download_target = local_path or configured_path
            try:
                import boto3

                s3 = boto3.client("s3", region_name=self.settings.aws_region)
                key = f"{self.settings.s3_model_prefix.rstrip('/')}/model.joblib"
                download_target.parent.mkdir(parents=True, exist_ok=True)
                s3.download_file(self.settings.s3_bucket, key, str(download_target))
                local_path = download_target
                logger.info(
                    "Downloaded model from S3",
                    extra={"bucket": self.settings.s3_bucket, "key": key, "model_path": str(download_target)},
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("S3 model download failed, falling back to local/naive: %s", e)

        if local_path is not None and local_path.exists():
            try:
                import joblib

                self.model = joblib.load(local_path)
                self.model_name = getattr(self.model, "model_name", local_path.stem)
                self.model_source = "trained_artifact"
                self.model_artifact_path = str(local_path)
                logger.info(
                    "Loaded model artifact",
                    extra={"model_path": str(local_path), "model_name": self.model_name, "model_source": self.model_source},
                )
                return
            except Exception as e:  # noqa: BLE001
                logger.warning("Failed to load model artifact (%s), using naive model: %s", local_path, e)

        self.model = None
        self.model_name = "naive-last-close"
        self.model_source = "naive_fallback"
        # Keep the checked path in logs/internal state only (not exposed by API response).
        self.model_artifact_path = str(local_path or configured_path)
        logger.info(
            "No trained model artifact loaded; using naive fallback",
            extra={"model_path": self.model_artifact_path, "model_source": self.model_source},
        )

    def _fetch_recent_prices(self, ticker: str) -> pd.DataFrame:
        """Fetch recent 5-minute bars for the configured data source.

        DATA_SOURCE=upstox uses the Upstox v3 provider (NSE equities + ^NSEI).
        All other policies keep using ml.src.ingest.download_ohlcv so backend and
        ML share one data-fetch path (yfinance with policy-controlled fallback).
        """
        if (self.settings.data_source or "").strip().lower() == "upstox":
            return self._fetch_upstox_prices(ticker)

        try:
            from ml.src.ingest import download_ohlcv
        except Exception:
            # Allow running from backend/ where repo root may not be on sys.path.
            import sys

            repo_root = Path(__file__).resolve().parents[3]
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            try:
                from ml.src.ingest import download_ohlcv  # type: ignore
            except Exception as e:  # noqa: BLE001
                raise RuntimeError(
                    "Shared ML ingest module (ml.src.ingest) is unavailable. Ensure project root is on PYTHONPATH."
                ) from e

        # Pass backend settings via env so the shared ingest module (used by ML scripts too)
        # enforces the same policy/timeout/cache behavior.
        os.environ["APP_ENV"] = self.settings.app_env
        os.environ["DATA_SOURCE"] = self.settings.data_source
        os.environ["YF_TIMEOUT_SECONDS"] = str(self.settings.yf_timeout_seconds)
        os.environ["PRICE_CACHE_TTL_SECONDS"] = str(self.settings.price_cache_ttl_seconds)

        # 5d of 5-minute bars provides enough history for feature calculation.
        try:
            df = download_ohlcv(
                ticker=ticker,
                period="5d",
                interval="5m",
                allow_fallback=self.settings.fallback_allowed,
            )
        except ValueError:
            raise
        except RuntimeError as e:
            msg = str(e).lower()
            if any(marker in msg for marker in _EMPTY_DATA_MARKERS):
                raise ValueError(
                    f"No recent market data available for '{ticker}' (outside market hours or unavailable symbol)."
                ) from e
            raise
        except Exception as e:  # noqa: BLE001
            # Surface HTTP 404 / upstream RequestException cleanly instead of generic 500.
            resp = getattr(e, "response", None)
            if getattr(resp, "status_code", None) == 404:
                raise ValueError(f"No market data found for ticker '{ticker}'.") from e
            raise RuntimeError(f"Failed to fetch market data for '{ticker}': {e}") from e
        if df is None or df.empty:
            raise ValueError(f"No price data returned for ticker '{ticker}'")
        # Propagate source metadata for API response/logging.
        self.last_data_source = str(df.attrs.get("source", "unknown"))
        self.last_data_source_note = str(df.attrs.get("source_note", ""))
        raw_currency = df.attrs.get("currency")
        self.last_currency = (
            raw_currency.strip().upper()
            if isinstance(raw_currency, str) and raw_currency.strip()
            else None
        )
        return df

    def _fetch_upstox_prices(self, ticker: str) -> pd.DataFrame:
        """Fetch 5-minute candles via the Upstox provider and record source metadata."""
        from app.services.providers.upstox_provider import UpstoxProvider

        provider = UpstoxProvider(self.settings.upstox_access_token)
        try:
            df = provider.fetch_5m_candles(ticker)
        except ValueError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"Failed to fetch market data for '{ticker}': {e}") from e

        if df is None or df.empty:
            raise ValueError(f"No price data returned for ticker '{ticker}'")

        self.last_data_source = str(df.attrs.get("source", "upstox"))
        self.last_data_source_note = str(df.attrs.get("source_note", ""))
        raw_currency = df.attrs.get("currency")
        self.last_currency = (
            raw_currency.strip().upper()
            if isinstance(raw_currency, str) and raw_currency.strip()
            else None
        )
        return df

    def predict(self, ticker: str) -> dict[str, Any]:
        ticker = validate_ticker(ticker)
        raw = self._fetch_recent_prices(ticker)
        if raw is None or raw.empty:
            raise ValueError(f"No price data returned for ticker '{ticker}'")
        if "close" not in raw.columns:
            raise ValueError("Price data missing 'close' column")

        feat = build_features(raw)
        if feat.empty:
            # minimal fallback if feature window is too small
            feat = raw.copy()
            feat["return_1"] = feat["close"].pct_change()
            feat = feat.dropna().copy()
        if feat.empty:
            raise ValueError(f"Not enough recent data to compute features for '{ticker}'")

        last_row = feat.iloc[-1]
        last_close = float(last_row["close"])

        # Model prediction (if a trained sklearn-like model is present) else naive
        predicted_close = None
        model_name = self.model_name
        model_source = self.model_source
        if self.model is not None:
            try:
                feature_cols = list(getattr(self.model, "feature_columns", FEATURE_COLUMNS))
                feature_cols = [c for c in feature_cols if c in feat.columns]
                if not feature_cols:
                    feature_cols = [c for c in FEATURE_COLUMNS if c in feat.columns]
                X = feat[feature_cols].tail(1).fillna(0.0).to_numpy()
                pred = self.model.predict(X)
                predicted_close = float(pred[0])
                model_name = getattr(self.model, "model_name", model_name)
                model_source = "trained_artifact"
            except Exception as e:  # noqa: BLE001
                logger.warning("Model inference failed, using naive fallback: %s", e)
                predicted_close = None

        if predicted_close is None:
            # naive baseline: last close + small drift from recent mean return
            recent_returns = feat["return_1"].dropna().tail(12) if "return_1" in feat.columns else pd.Series(dtype=float)
            drift = float(recent_returns.mean()) if not recent_returns.empty else 0.0
            predicted_close = last_close * (1 + drift)
            model_name = "naive-last-close+drift"
            model_source = "naive_fallback"

        change_pct = ((predicted_close - last_close) / last_close) * 100 if last_close else 0.0

        def _opt_float(val: Any) -> float | None:
            if val is None or pd.isna(val):
                return None
            return float(val)

        recent_prices: list[dict[str, Any]] = []
        tail = raw.tail(24)
        for _, row in tail.iterrows():
            ts = row.get("timestamp")
            if isinstance(ts, pd.Timestamp):
                ts_dt = ts.to_pydatetime()
            elif isinstance(ts, datetime):
                ts_dt = ts
            else:
                ts_dt = datetime.now(UTC)
            if ts_dt.tzinfo is None:
                ts_dt = ts_dt.replace(tzinfo=UTC)
            recent_prices.append(
                {
                    "timestamp": ts_dt,
                    "open": _opt_float(row.get("open")),
                    "high": _opt_float(row.get("high")),
                    "low": _opt_float(row.get("low")),
                    "close": float(row["close"]),
                    "volume": _opt_float(row.get("volume")),
                }
            )

        data_source = getattr(self, "last_data_source", "unknown")
        data_source_note = getattr(self, "last_data_source_note", "")
        currency = getattr(self, "last_currency", None)
        if currency is None:
            raw_currency = raw.attrs.get("currency")
            if isinstance(raw_currency, str) and raw_currency.strip():
                currency = raw_currency.strip().upper()

        return {
            "ticker": ticker,
            "horizon_minutes": self.settings.prediction_horizon_minutes,
            "generated_at": datetime.now(UTC),
            "last_close": round(last_close, 4),
            "predicted_close": round(float(predicted_close), 4),
            "predicted_change_pct": round(float(change_pct), 4),
            "currency": currency,
            "model_name": model_name,
            "model_source": model_source,
            "data_source": data_source,
            "data_source_note": data_source_note,
            "validated": False,
            "disclaimer": "Educational project only. Not financial advice. Predictions may be wrong.",
            "recent_prices": recent_prices,
        }
