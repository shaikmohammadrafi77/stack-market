"""Test fixtures for backend API tests.

Tests must not use the network. External services (yfinance/S3) are mocked.
DB uses a local SQLite test file.
"""
from __future__ import annotations

import os
from collections.abc import Generator

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure test settings are deterministic before importing app modules.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("S3_BUCKET", "stockmarket01")
os.environ.setdefault("USE_S3_MODEL", "false")
# Never use real Upstox credentials or open an upstream stream in unit tests.
os.environ["UPSTOX_ACCESS_TOKEN"] = ""
os.environ["UPSTOX_WS_ENABLED"] = "false"

import app.api.routes as routes  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def test_db_session() -> Generator:
    """In-memory SQLite session for tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture(autouse=True)
def _reset_caches_and_metrics() -> Generator[None, None, None]:
    get_settings.cache_clear()
    routes._prediction_service = None
    from app import main as main_module

    for key in main_module._METRICS:
        main_module._METRICS[key].clear()
    yield
    get_settings.cache_clear()
    routes._prediction_service = None


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, test_db_session) -> Generator[TestClient, None, None]:
    # Avoid side effects during startup in tests.
    monkeypatch.setattr(Base.metadata, "create_all", lambda bind=None: None)

    def override_get_db():
        try:
            yield test_db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def client_no_db_override(monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    """Client without DB override (for tests that mock db dependency themselves)."""
    monkeypatch.setattr(Base.metadata, "create_all", lambda bind=None: None)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def sample_price_df() -> pd.DataFrame:
    # 80 rows of 5-minute bars (enough for feature calculation)
    rows = 80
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
