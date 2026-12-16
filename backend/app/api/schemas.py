from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    env: str
    time_utc: datetime
    database_configured: bool
    s3_bucket: str
    s3_model_enabled: bool


class DBHealthResponse(BaseModel):
    status: str
    database: str
    detail: str | None = None


class S3HealthResponse(BaseModel):
    ok: bool
    bucket: str
    region: str
    error: str | None = None


class PredictionRequest(BaseModel):
    ticker: str = Field(default="AAPL", min_length=1, max_length=15, description="Stock ticker symbol")


class PredictionPoint(BaseModel):
    timestamp: datetime
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float
    volume: float | None = None


class PredictionResponse(BaseModel):
    ticker: str
    horizon_minutes: int
    generated_at: datetime
    last_close: float
    predicted_close: float
    predicted_change_pct: float
    currency: str | None = Field(default=None, description="Price currency reported by data source (e.g. USD, INR)")
    model_name: str
    model_source: str = Field(description="Which predictor ran: 'trained_artifact' or 'naive_fallback'")
    data_source: str = Field(description="Data source used for recent prices (e.g. yahoo_chart_api_fallback)")
    data_source_note: str | None = Field(default=None, description="Human-readable source/fallback note")
    validated: bool = Field(default=False, description="Whether the served model has been validated on unseen data (always false for this milestone)")
    disclaimer: str
    recent_prices: list[PredictionPoint] = Field(default_factory=list)


class PredictionHistoryItem(BaseModel):
    id: int
    ticker: str
    horizon_minutes: int
    last_close: float
    predicted_close: float
    predicted_change_pct: float
    model_name: str
    created_at: datetime | None = None


class PredictionHistoryResponse(BaseModel):
    items: list[PredictionHistoryItem]
    count: int


class ErrorResponse(BaseModel):
    error: str
    detail: str
    path: str | None = None


class ModelMetricsResponse(BaseModel):
    available: bool
    source_path: str
    metrics: dict[str, Any] | None = None
    message: str | None = None

