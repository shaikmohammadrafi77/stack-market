from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
)
from sqlalchemy import desc, text
from sqlalchemy.orm import Session

from app.api.schemas import (
    AlertOutcomeRequest,
    AssistantChatRequest,
    DBHealthResponse,
    HealthResponse,
    LivePriceResponse,
    ModelMetricsResponse,
    PaperAccountCreate,
    PaperCloseRequest,
    PaperMarkRequest,
    PaperOrderRequest,
    PredictionHistoryResponse,
    PredictionResponse,
    S3HealthResponse,
)
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.services.analysis import alert_manager
from app.services.analysis import paper as paper_service
from app.services.analysis.market_data import MarketDataUnavailable
from app.services.analysis.paper import RiskRejection
from app.services.analysis.scanner import scan_nifty50
from app.services.analysis.service import AnalysisService
from app.services.analysis.timeframes import ensure_timeframe
from app.services.analysis.universe import UniverseUnavailable, fetch_nifty50
from app.services.db_models import PredictionRecord
from app.services.live_price_service import LivePriceService
from app.services.metrics_service import load_metrics
from app.services.prediction_service import PredictionService, validate_ticker
from app.services.providers.upstox_provider import UpstoxAuthError
from app.services.s3_service import S3Service
from app.services.upstox_stream_manager import UpstoxStreamManager

router = APIRouter()
logger = logging.getLogger(__name__)

_prediction_service: PredictionService | None = None
live_price_service = LivePriceService()

LIVE_AUTH_ERROR = (
    "Upstox authentication required or expired. "
    "Set a valid UPSTOX_ACCESS_TOKEN (Upstox Analytics Token or OAuth access token) "
    "in the project root .env and restart the backend."
)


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


@router.get("/live/{ticker}", response_model=LivePriceResponse, tags=["live"])
def live_price(ticker: str, settings: Settings = Depends(get_settings)) -> LivePriceResponse:
    """Return the latest traded price for ``ticker`` (Upstox LTP, 2-second cache).

    Enabled when ``DATA_SOURCE`` is ``upstox`` or ``auto``. Live quotes always
    come from Upstox; there is no Yahoo/simulated fallback for this endpoint.
    Authentication failures surface as HTTP 401 with a token-configuration
    message; the access token is never returned.
    """
    if (settings.data_source or "").strip().lower() not in {"auto", "upstox"}:
        raise HTTPException(
            status_code=400,
            detail="Live price polling is available only when DATA_SOURCE is upstox or auto.",
        )

    try:
        payload = live_price_service.get_quote(ticker, settings)
    except UpstoxAuthError as exc:
        # Do not echo provider internals: keep the login instruction stable.
        logger.warning("Live price authentication failed", extra={"ticker": ticker})
        raise HTTPException(status_code=401, detail=LIVE_AUTH_ERROR) from exc
    except ValueError as exc:
        logger.warning("Live price request rejected", extra={"ticker": ticker})
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Live price upstream failure",
            extra={"ticker": ticker, "error": type(exc).__name__},
        )
        raise HTTPException(
            status_code=502,
            detail="Live price unavailable: Upstox API request failed.",
        ) from exc

    return LivePriceResponse(**payload)


_stream_manager: UpstoxStreamManager | None = None


def get_stream_manager(settings: Settings = Depends(get_settings)) -> UpstoxStreamManager:
    """Return the single shared WebSocket stream manager for this process."""
    global _stream_manager
    if _stream_manager is None or _stream_manager.settings is not settings:
        _stream_manager = UpstoxStreamManager(settings)
    return _stream_manager


@router.get("/live/stream/status", tags=["live"])
def live_stream_status(
    manager: UpstoxStreamManager = Depends(get_stream_manager),
) -> dict:
    """Diagnostics for the backend-managed Upstox WebSocket feed.

    The stream is only started when a browser connects to ``/api/ws/live``;
    this endpoint never opens an upstream connection by itself.
    """
    return manager.status()


@router.websocket("/ws/live")
async def live_stream_socket(
    websocket: WebSocket,
    manager: UpstoxStreamManager = Depends(get_stream_manager),
) -> None:
    """Stream Upstox LTPC ticks to the browser from one shared upstream feed.

    REST ``/api/live/{ticker}`` remains the fallback when this stream is
    disabled, unauthenticated or not subscribed to the requested ticker.
    """
    await websocket.accept()

    if not manager.enabled:
        await websocket.send_json(
            {
                "type": "error",
                "code": "stream_disabled",
                "detail": (
                    "Upstox WebSocket stream is unavailable. "
                    "Requires DATA_SOURCE=auto|upstox, UPSTOX_ACCESS_TOKEN and "
                    "UPSTOX_WS_ENABLED=true."
                ),
            }
        )
        await websocket.close(code=1013)
        return

    await manager.start()
    queue = manager.subscribe()
    await websocket.send_json({"type": "status", **manager.status()})

    async def sender() -> None:
        while True:
            try:
                envelope = await asyncio.wait_for(queue.get(), timeout=10)
            except TimeoutError:
                envelope = {"type": "status", **manager.status()}
            await websocket.send_json(envelope)

    async def receiver() -> None:
        async for _ in websocket.iter_text():
            # Clients do not send commands yet; reading detects disconnects.
            pass

    sender_task = asyncio.create_task(sender())
    receiver_task = asyncio.create_task(receiver())
    try:
        done, pending = await asyncio.wait(
            {sender_task, receiver_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in pending:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for task in done:
            with contextlib.suppress(Exception):
                task.result()
    finally:
        manager.unsubscribe(queue)
        await manager.stop_if_idle()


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


# ---------------------------------------------------------------------------
# Multi-timeframe analysis, scanner, paper trading and backtesting
# ---------------------------------------------------------------------------

_analysis_service: AnalysisService | None = None

ANALYSIS_UNAVAILABLE = (
    "Analysis data is unavailable from the configured provider. "
    "Check the provider credentials, network access and market hours."
)


def get_analysis_service(settings: Settings = Depends(get_settings)) -> AnalysisService:
    """Return a cached AnalysisService bound to the current settings object."""
    global _analysis_service
    if _analysis_service is None or _analysis_service.settings is not settings:
        _analysis_service = AnalysisService(settings)
    return _analysis_service


def _map_analysis_error(exc: Exception, *, ticker: str | None = None) -> HTTPException:
    if isinstance(exc, UpstoxAuthError):
        logger.warning("Analysis authentication failed", extra={"ticker": ticker})
        return HTTPException(status_code=401, detail=LIVE_AUTH_ERROR)
    if isinstance(exc, (MarketDataUnavailable, UniverseUnavailable)):
        logger.warning("Analysis data unavailable: %s", exc)
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, ValueError):
        logger.warning("Analysis request rejected", extra={"ticker": ticker})
        return HTTPException(status_code=400, detail=str(exc))
    logger.warning(
        "Analysis upstream failure", extra={"ticker": ticker, "error": type(exc).__name__}
    )
    return HTTPException(status_code=502, detail=ANALYSIS_UNAVAILABLE)


@router.get("/analysis/{ticker}", tags=["analysis"])
def analysis(
    ticker: str,
    sector: str | None = Query(default=None, description="Optional verified index alias, e.g. ^NSEBANK"),
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Full nine-timeframe analysis and BUY/SELL/WAIT/NO TRADE decision."""
    try:
        normalized = validate_ticker(ticker)
        return service.analyze(normalized, sector=sector)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc, ticker=ticker) from exc


@router.get("/candles/{ticker}", tags=["analysis"])
def candles(
    ticker: str,
    timeframe: str = Query(default="1H", description="One of 1Y,1MO,1W,1D,1H,30M,15M,5M,1MIN"),
    limit: int = Query(default=300, ge=10, le=1500),
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Candles, support/resistance and detected patterns for one timeframe."""
    try:
        normalized = validate_ticker(ticker)
        key = ensure_timeframe(timeframe)
        return service.candles(normalized, timeframe=key, limit=limit)
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc, ticker=ticker) from exc


@router.get("/validation/{ticker}", tags=["analysis"])
def validation(
    ticker: str,
    timeframe: str = Query(default="1D", description="One of 1Y,1MO,1W,1D,1H,30M,15M,5M,1MIN"),
    equity: float = Query(default=100_000.0, gt=0),
    risk_pct: float = Query(default=1.0, gt=0, le=2.0),
    instrument_type: str | None = Query(default=None, description="stock, index, future or etf"),
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Validated Turtle/mean-reversion/momentum engines, regime, data quality and risk."""
    try:
        normalized = validate_ticker(ticker)
        key = ensure_timeframe(timeframe)
        return service.validation(
            normalized,
            timeframe=key,
            equity=equity,
            risk_pct=risk_pct,
            instrument_type=instrument_type,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc, ticker=ticker) from exc


@router.get("/forecast/{ticker}", tags=["desk"])
def forecast(
    ticker: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """15-minute scenario forecast from completed candles (uncalibrated)."""
    try:
        return service.forecast(validate_ticker(ticker))
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc, ticker=ticker) from exc


@router.get("/news", tags=["desk"])
def news(service: AnalysisService = Depends(get_analysis_service)) -> dict:
    """Genuine configured news only; UNAVAILABLE when no source is configured."""
    return service.news()


@router.get("/desk/{ticker}", tags=["desk"])
def desk(
    ticker: str,
    timeframe: str = Query(default="5M", description="One of 1Y,1MO,1W,1D,1H,30M,15M,5M,1MIN"),
    equity: float = Query(default=100_000.0, gt=0),
    risk_pct: float = Query(default=1.0, gt=0, le=2.0),
    db: Session = Depends(get_db),
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """AI desk: analysis, forecast, news, alerts, confluence, paper state."""
    try:
        normalized = validate_ticker(ticker)
        key = ensure_timeframe(timeframe)
        payload = service.desk(
            normalized, timeframe=key, equity=equity, risk_pct=risk_pct
        )
        payload["alerts_persisted"] = alert_manager.sync_alerts(
            db, ticker=normalized, alerts=payload.get("alerts") or []
        )
        account = paper_service.get_or_create_account(db)
        payload["paper"] = {
            "account": paper_service.account_state(db, account),
            "performance": paper_service.performance(db, account),
        }
        return payload
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc, ticker=ticker) from exc


@router.post("/assistant/chat", tags=["desk"])
def assistant_chat(
    payload: AssistantChatRequest,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Grounded chart assistant; discloses unavailable information."""
    try:
        normalized = validate_ticker(payload.ticker)
        key = ensure_timeframe(payload.timeframe)
        return service.chat(normalized, timeframe=key, question=payload.question)
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc, ticker=payload.ticker) from exc


@router.get("/agent/alerts", tags=["desk"])
def agent_alerts(
    ticker: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    """Persisted alerts with dedupe keys and outcomes."""
    try:
        normalized = validate_ticker(ticker) if ticker else None
        return {"items": alert_manager.list_alerts(db, ticker=normalized, limit=limit)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/agent/alerts/{alert_id}/outcome", tags=["desk"])
def agent_alert_outcome(
    alert_id: int,
    payload: AlertOutcomeRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Record a final alert outcome. Terminal outcomes cannot be reopened."""
    try:
        return alert_manager.record_outcome(
            db, alert_id=alert_id, outcome=payload.outcome, price=payload.price
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/scanner", tags=["analysis"])
def scanner(
    limit: int = Query(default=12, ge=1, le=50),
    max_symbols: int = Query(default=12, ge=1, le=50),
    workers: int = Query(default=3, ge=1, le=4),
    symbols: list[str] | None = Query(default=None),
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Scan current NIFTY 50 constituents for multi-timeframe setups."""
    try:
        return scan_nifty50(
            service,
            limit=limit,
            symbols=symbols,
            max_symbols=max_symbols,
            workers=workers,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc) from exc


@router.get("/universe/nifty50", tags=["analysis"])
def nifty50_universe() -> dict:
    """Current NIFTY 50 constituents from the official NSE archive."""
    try:
        return fetch_nifty50()
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc) from exc


@router.get("/backtest/{ticker}", tags=["backtest"])
def backtest(
    ticker: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Walk-forward and chronological backtest for the daily baseline strategy."""
    try:
        normalized = validate_ticker(ticker)
        return service.backtest(normalized)
    except Exception as exc:  # noqa: BLE001
        raise _map_analysis_error(exc, ticker=ticker) from exc


def _paper_account_payload(db: Session, account) -> dict:
    return {
        **paper_service.account_state(db, account),
        "performance": paper_service.performance(db, account),
        "journal": paper_service.journal_entries(db, account, limit=20),
    }


def _paper_error(exc: RiskRejection) -> HTTPException:
    return HTTPException(status_code=422, detail=f"[{exc.rule}] {exc.detail}")


@router.get("/paper/account", tags=["paper"])
def paper_account(db: Session = Depends(get_db)) -> dict:
    """Paper account state, risk status and performance (simulated only)."""
    account = paper_service.get_or_create_account(db)
    return _paper_account_payload(db, account)


@router.post("/paper/account", tags=["paper"])
def paper_account_create(
    payload: PaperAccountCreate | None = None, db: Session = Depends(get_db)
) -> dict:
    """Create or reset the paper account. Deletes prior paper trades."""
    payload = payload or PaperAccountCreate()
    account = paper_service.reset_account(
        db,
        initial_capital=payload.initial_capital,
        risk_per_trade_pct=payload.risk_per_trade_pct,
        max_daily_loss_pct=payload.max_daily_loss_pct,
        max_open_positions=payload.max_open_positions,
        max_drawdown_pct=payload.max_drawdown_pct,
        min_risk_reward=payload.min_risk_reward,
        enforce_session=payload.enforce_session,
    )
    return _paper_account_payload(db, account)


@router.post("/paper/orders", tags=["paper"])
def paper_order(payload: PaperOrderRequest, db: Session = Depends(get_db)) -> dict:
    """Open a simulated position after every risk gate passes."""
    account = paper_service.get_or_create_account(db)
    try:
        normalized = validate_ticker(payload.ticker)
        return paper_service.place_order(
            db,
            account,
            ticker=normalized,
            side=payload.side,
            entry_price=payload.entry_price,
            stop_loss=payload.stop_loss,
            target_1=payload.target_1,
            target_2=payload.target_2,
            quantity=payload.quantity,
            setup_type=payload.setup_type,
            confluence_score=payload.confluence_score,
            notes=payload.notes,
        )
    except RiskRejection as exc:
        raise _paper_error(exc) from exc


@router.get("/paper/trades", tags=["paper"])
def paper_trades(
    status: str | None = Query(default=None, pattern="^(open|closed)$"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    account = paper_service.get_or_create_account(db)
    return {
        "items": paper_service.list_trades(db, account, status=status, limit=limit),
        "account": paper_service.account_state(db, account),
    }


@router.get("/paper/journal", tags=["paper"])
def paper_journal(
    limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)
) -> dict:
    account = paper_service.get_or_create_account(db)
    return {"items": paper_service.journal_entries(db, account, limit=limit)}


@router.post("/paper/trades/{trade_id}/close", tags=["paper"])
def paper_close(
    trade_id: int,
    payload: PaperCloseRequest | None = None,
    db: Session = Depends(get_db),
) -> dict:
    payload = payload or PaperCloseRequest()
    account = paper_service.get_or_create_account(db)
    try:
        return paper_service.close_trade(
            db, account, trade_id, price=payload.price, reason=payload.reason
        )
    except RiskRejection as exc:
        status = 404 if exc.rule == "trade_not_found" else 409
        raise HTTPException(status_code=status, detail=f"[{exc.rule}] {exc.detail}") from exc


@router.post("/paper/trades/{trade_id}/mark", tags=["paper"])
def paper_mark(
    trade_id: int, payload: PaperMarkRequest, db: Session = Depends(get_db)
) -> dict:
    """Mark to market; closes automatically on stop or target breach."""
    account = paper_service.get_or_create_account(db)
    try:
        return paper_service.mark_trade(db, account, trade_id, price=payload.price)
    except RiskRejection as exc:
        status = 404 if exc.rule == "trade_not_found" else 422
        raise HTTPException(status_code=status, detail=f"[{exc.rule}] {exc.detail}") from exc


@router.get("/risk/config", tags=["risk"])
def risk_config(db: Session = Depends(get_db)) -> dict:
    account = paper_service.get_or_create_account(db)
    state = paper_service.account_state(db, account)
    return {
        "mode": "paper",
        "real_money_execution": False,
        "limits": state["risk"],
        "status": state["risk_status"],
        "equity": state["equity"],
        "drawdown_pct": state["drawdown_pct"],
        "daily_loss_pct": state["daily_loss_pct"],
        "open_positions": state["open_positions"],
        "rules": [
            "Stop-loss is mandatory for every order.",
            "Risk per trade defaults to 1% of equity.",
            "Daily loss, drawdown, open-position and cooldown limits block new entries.",
            "Minimum risk/reward is 1.5.",
            "One open position per ticker; no averaging down.",
            "Signals expire; entry zones are bounded.",
        ],
    }
