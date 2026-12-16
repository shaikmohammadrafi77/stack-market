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


class LivePriceResponse(BaseModel):
    """Latest traded price for one Upstox instrument (LTP Quotes V3)."""

    ticker: str
    ltp: float = Field(description="Last traded price reported by Upstox")
    previous_close: float | None = Field(
        default=None, description="Previous trading day's close (used for the day change)"
    )
    change: float | None = Field(default=None, description="ltp - previous_close")
    change_percent: float | None = Field(default=None, description="Day change as a percentage")
    timestamp_utc: datetime = Field(description="Time the quote was observed (UTC)")
    timestamp_ist: datetime = Field(description="Same instant in IST (+05:30)")
    source: str = Field(default="upstox", description="Market data provider")
    market_open: bool = Field(description="NSE regular session status at response time")
    currency: str = Field(default="INR")


class ErrorResponse(BaseModel):
    error: str
    detail: str
    path: str | None = None


class ModelMetricsResponse(BaseModel):
    available: bool
    source_path: str
    metrics: dict[str, Any] | None = None
    message: str | None = None


class PaperAccountCreate(BaseModel):
    """Create or reset the single paper account. No real money is involved."""

    initial_capital: float | None = Field(default=None, gt=0, le=1_000_000_000)
    risk_per_trade_pct: float | None = Field(default=None, gt=0, le=10)
    max_daily_loss_pct: float | None = Field(default=None, gt=0, le=50)
    max_open_positions: int | None = Field(default=None, ge=1, le=50)
    max_drawdown_pct: float | None = Field(default=None, gt=0, le=90)
    min_risk_reward: float | None = Field(default=None, ge=1.0, le=10)
    enforce_session: bool | None = None


class PaperOrderRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=20)
    side: str = Field(description="BUY/long or SELL/short")
    entry_price: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    target_1: float = Field(gt=0)
    target_2: float | None = Field(default=None, gt=0)
    quantity: int | None = Field(default=None, ge=1, le=1_000_000)
    setup_type: str | None = Field(default=None, max_length=80)
    confluence_score: int | None = Field(default=None, ge=0, le=100)
    notes: str | None = Field(default=None, max_length=1000)


class PaperCloseRequest(BaseModel):
    price: float | None = Field(default=None, gt=0, description="Exit price; defaults to entry")
    reason: str = Field(default="manual", max_length=40)


class PaperMarkRequest(BaseModel):
    price: float = Field(gt=0)


class ScannerQuery(BaseModel):
    limit: int = Field(default=12, ge=1, le=50)
    symbols: list[str] | None = None
    max_symbols: int | None = Field(default=None, ge=1, le=50)
    workers: int = Field(default=3, ge=1, le=4)


class AssistantChatRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=20)
    timeframe: str = Field(default="5M", max_length=6)
    question: str = Field(min_length=1, max_length=500)


class AlertOutcomeRequest(BaseModel):
    outcome: str = Field(
        description=(
            "entry_triggered, target_1_hit, stop_loss_hit, target_2_hit, invalidated, expired or no_trade"
        )
    )
    price: float | None = Field(default=None, gt=0)

