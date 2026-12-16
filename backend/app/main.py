import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import router
from app.core.config import get_settings
from app.core.database import Base, engine
from app.core.logging import setup_logging
from app.services import db_models  # noqa: F401 - ensure models are registered

logger = logging.getLogger(__name__)

settings = get_settings()
setup_logging(settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Creates tables for local dev / first-run. For production use Alembic migrations.
    try:
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables ensured")
    except Exception as e:  # noqa: BLE001
        # Do not crash app on boot if DB is temporarily unavailable; health endpoint will report status.
        logger.warning("Could not initialize database tables: %s", e)
    yield


app = FastAPI(
    title="Stock Predictor API",
    version="0.1.0",
    description="Educational stock price prediction API (not financial advice).",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Simple in-process Prometheus-style metrics (no extra dependency).
_METRICS = {
    "http_requests_total": {},  # (method, path, status) -> count
    "http_request_duration_ms_sum": {},  # (method, path) -> sum
    "http_request_duration_ms_count": {},  # (method, path) -> count
}


def _metrics_inc(counter_name: str, key: tuple, value: float = 1.0) -> None:
    bucket = _METRICS[counter_name]
    bucket[key] = bucket.get(key, 0.0) + value


@app.middleware("http")
async def request_logging_and_metrics(request: Request, call_next):
    request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
    request.state.request_id = request_id
    start = time.perf_counter()
    method = request.method
    path = request.url.path

    try:
        response = await call_next(request)
    except Exception:
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        _metrics_inc("http_requests_total", (method, path, "500"))
        _metrics_inc("http_request_duration_ms_sum", (method, path), duration_ms)
        _metrics_inc("http_request_duration_ms_count", (method, path), 1.0)
        logger.exception(
            "Unhandled request error",
            extra={"request_id": request_id, "method": method, "path": path, "duration_ms": duration_ms},
        )
        raise

    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    status = str(response.status_code)
    _metrics_inc("http_requests_total", (method, path, status))
    _metrics_inc("http_request_duration_ms_sum", (method, path), duration_ms)
    _metrics_inc("http_request_duration_ms_count", (method, path), 1.0)

    response.headers["x-request-id"] = request_id
    logger.info(
        "request completed",
        extra={
            "request_id": request_id,
            "method": method,
            "path": path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    logger.warning(
        "http error",
        extra={
            "request_id": getattr(request.state, "request_id", None),
            "method": request.method,
            "path": request.url.path,
            "status_code": exc.status_code,
        },
    )
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": "http_error", "detail": detail, "path": request.url.path},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.warning(
        "validation error",
        extra={
            "request_id": getattr(request.state, "request_id", None),
            "method": request.method,
            "path": request.url.path,
            "status_code": 422,
        },
    )
    return JSONResponse(
        status_code=422,
        content={
            "error": "validation_error",
            "detail": "Invalid request parameters",
            "path": request.url.path,
            "errors": exc.errors(),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception(
        "unhandled error",
        extra={
            "request_id": getattr(request.state, "request_id", None),
            "method": request.method,
            "path": request.url.path,
            "status_code": 500,
        },
    )
    return JSONResponse(
        status_code=500,
        content={"error": "internal_server_error", "detail": "Internal server error", "path": request.url.path},
    )


app.include_router(router, prefix="/api")


@app.get("/")
def root() -> dict:
    return {"message": "Stock Predictor API", "docs": "/docs", "health": "/api/health", "metrics": "/metrics"}


@app.get("/health")
def health_alias() -> dict:
    # Simple liveness alias (README asks for /health). Full status is at /api/health.
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> Response:
    # Prometheus text exposition format (minimal, real counters/histogram sums).
    lines: list[str] = []
    lines.append("# HELP app_info Application info")
    lines.append("# TYPE app_info gauge")
    lines.append(f'app_info{{service="stock-predictor-backend",env="{settings.app_env}"}} 1')
    lines.append("# HELP app_up Application up status")
    lines.append("# TYPE app_up gauge")
    lines.append("app_up 1")

    lines.append("# HELP http_requests_total Total HTTP requests")
    lines.append("# TYPE http_requests_total counter")
    for (method, path, status), value in sorted(_METRICS["http_requests_total"].items()):
        lines.append(f'http_requests_total{{method="{method}",path="{path}",status="{status}"}} {int(value)}')

    lines.append("# HELP http_request_duration_ms_sum Total HTTP request duration in milliseconds")
    lines.append("# TYPE http_request_duration_ms_sum counter")
    for (method, path), value in sorted(_METRICS["http_request_duration_ms_sum"].items()):
        lines.append(f'http_request_duration_ms_sum{{method="{method}",path="{path}"}} {value:.2f}')

    lines.append("# HELP http_request_duration_ms_count Total HTTP request observations")
    lines.append("# TYPE http_request_duration_ms_count counter")
    for (method, path), value in sorted(_METRICS["http_request_duration_ms_count"].items()):
        lines.append(f'http_request_duration_ms_count{{method="{method}",path="{path}"}} {int(value)}')

    body = "\n".join(lines) + "\n"
    return Response(content=body, media_type="text/plain; version=0.0.4; charset=utf-8")
