from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, text
from sqlalchemy.orm import Session

from app.api.schemas import (
    DBHealthResponse,
    HealthResponse,
    ModelMetricsResponse,
    PredictionHistoryResponse,
    PredictionResponse,
    S3HealthResponse,
)
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.services.db_models import PredictionRecord
from app.services.metrics_service import load_metrics
from app.services.prediction_service import PredictionService, validate_ticker
from app.services.s3_service import S3Service

router = APIRouter()
logger = logging.getLogger(__name__)

_prediction_service: PredictionService | None = None


def get_prediction_service(settings: Settings = Depends(get_settings)) -> PredictionService:
    """Return a cached PredictionService instance (simple app-level singleton)."""
    global _prediction_service
    if _prediction_service is None:
        _prediction_service = PredictionService(settings)
    return _prediction_service


@router.get("/health", response_model=HealthResponse, tags=["health"])
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    db_configured = bool(settings.database_url or (settings.db_host and settings.db_user))
    return HealthResponse(
        status="ok",
        env=settings.app_env,
        time_utc=datetime.now(UTC),
        database_configured=db_configured,
        s3_bucket=settings.s3_bucket,
        s3_model_enabled=settings.use_s3_model,
    )


@router.get("/health/db", response_model=DBHealthResponse, tags=["health"])
def health_db(db: Session = Depends(get_db)) -> DBHealthResponse:
    """Verify DB connectivity (works for local SQLite or AWS RDS Postgres)."""
    try:
        db.execute(text("SELECT 1"))
        return DBHealthResponse(status="ok", database="connected")
    except Exception as e:  # noqa: BLE001
        logger.warning("Database health check failed: %s", e)
        raise HTTPException(status_code=503, detail="Database connectivity check failed") from e


@router.get("/health/s3", response_model=S3HealthResponse, tags=["health"])
def health_s3(settings: Settings = Depends(get_settings)) -> S3HealthResponse:
    """Check access to the configured S3 bucket (HeadBucket)."""
    svc = S3Service(settings)
    result = svc.ping()
    return S3HealthResponse(**result)


@router.get("/model-metrics", response_model=ModelMetricsResponse, tags=["model"])
def model_metrics() -> ModelMetricsResponse:
    """Return latest saved training/evaluation metrics from ml/artifacts/metrics.json if present."""
    path = "ml/artifacts/metrics.json"
    data = load_metrics(path)
    if not data:
        return ModelMetricsResponse(
            available=False,
            source_path=path,
            message="No metrics artifact found yet. Run the ML training/evaluation pipeline to generate ml/artifacts/metrics.json.",
        )
    return ModelMetricsResponse(available=True, source_path=path, metrics=data)


@router.get("/history", response_model=PredictionHistoryResponse, tags=["predictions"])
@router.get("/predictions/history", response_model=PredictionHistoryResponse, include_in_schema=False)
def prediction_history(
    ticker: str | None = Query(default=None, min_length=1, max_length=15),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PredictionHistoryResponse:
    """Return recent prediction records stored in the database."""
    try:
        normalized_ticker = validate_ticker(ticker) if ticker is not None else None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    try:
        q = db.query(PredictionRecord)
        if normalized_ticker:
            q = q.filter(PredictionRecord.ticker == normalized_ticker)
        rows = q.order_by(desc(PredictionRecord.created_at)).limit(limit).all()
        items = [
            {
                "id": r.id,
                "ticker": r.ticker,
                "horizon_minutes": r.horizon_minutes,
                "last_close": r.last_close,
                "predicted_close": r.predicted_close,
                "predicted_change_pct": r.predicted_change_pct,
                "model_name": r.model_name,
                "created_at": r.created_at,
            }
            for r in rows
        ]
        return PredictionHistoryResponse(items=items, count=len(items))
    except Exception as e:  # noqa: BLE001
        logger.exception("Failed to read prediction history")
        raise HTTPException(status_code=500, detail="Failed to read prediction history") from e


@router.get("/predict", response_model=PredictionResponse, tags=["predictions"])
def predict(
    ticker: str = Query(default="AAPL", min_length=1, max_length=15),
    service: PredictionService = Depends(get_prediction_service),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> PredictionResponse:
    """Return a 1-hour-ahead close prediction for the requested ticker."""
    try:
        normalized = validate_ticker(ticker)
    except ValueError as e:
        logger.warning("Invalid ticker rejected", extra={"ticker": ticker})
        raise HTTPException(status_code=400, detail=str(e)) from e

    if (settings.app_env or "").strip().lower() != "development":
        logger.warning(
            "Prediction blocked outside development",
            extra={"ticker": normalized, "app_env": settings.app_env},
        )
        raise HTTPException(
            status_code=503,
            detail="Predictions are development-only: no production data source is configured.",
        )
    try:
        result = service.predict(normalized)
    except ValueError as e:
        logger.warning("Prediction request rejected", extra={"ticker": normalized})
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        logger.exception("Prediction failed", extra={"ticker": normalized})
        raise HTTPException(status_code=500, detail="Prediction failed") from e

    # Persist prediction record (best-effort; do not fail the response if DB write fails).
    try:
        rec = PredictionRecord(
            ticker=result["ticker"],
            horizon_minutes=result["horizon_minutes"],
            last_close=result["last_close"],
            predicted_close=result["predicted_close"],
            predicted_change_pct=result["predicted_change_pct"],
            confidence_low=0.0,
            confidence_high=0.0,
            model_name=result["model_name"],
        )
        db.add(rec)
        db.commit()
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.warning("Failed to persist prediction record: %s", e)

    return PredictionResponse(**result)
