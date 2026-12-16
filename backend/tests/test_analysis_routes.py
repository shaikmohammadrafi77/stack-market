"""API tests for analysis, scanner, paper trading and backtest routes."""

from __future__ import annotations

import pytest

from app.api import routes
from app.main import app
from app.services.analysis.market_data import MarketDataUnavailable
from app.services.analysis.universe import UniverseUnavailable
from app.services.providers.upstox_provider import UpstoxAuthError


class FakeAnalysisService:
    def __init__(self, payload: dict | None = None, error: Exception | None = None):
        self.payload = payload or {
            "ticker": "AAPL",
            "decision": {
                "decision": "NO TRADE",
                "direction": None,
                "confluence_score": 0,
                "confidence": None,
                "confidence_status": "uncalibrated",
            },
            "timeframes": {},
        }
        self.error = error
        self.calls: list[tuple] = []

    def analyze(self, ticker: str, *, sector: str | None = None):
        self.calls.append(("analyze", ticker, sector))
        if self.error:
            raise self.error
        return {**self.payload, "ticker": ticker}

    def candles(self, ticker: str, *, timeframe: str = "1H", limit: int = 300):
        self.calls.append(("candles", ticker, timeframe, limit))
        if self.error:
            raise self.error
        return {"ticker": ticker, "timeframe": timeframe, "candles": []}

    def backtest(self, ticker: str):
        self.calls.append(("backtest", ticker))
        if self.error:
            raise self.error
        return {"ticker": ticker, "full_sample": {"available": False}}

    def validation(self, ticker: str, *, timeframe: str = "1D", equity: float = 100000.0,
                   risk_pct: float = 1.0, instrument_type: str | None = None):
        self.calls.append(("validation", ticker, timeframe, equity, risk_pct, instrument_type))
        if self.error:
            raise self.error
        return {"ticker": ticker, "timeframe": timeframe, "decision": {"decision": "NO TRADE"}}

    def forecast(self, ticker: str):
        self.calls.append(("forecast", ticker))
        if self.error:
            raise self.error
        return {"ticker": ticker, "status": "ok"}

    def news(self):
        self.calls.append(("news",))
        return {"status": "UNAVAILABLE", "items": []}

    def desk(self, ticker: str, *, timeframe: str = "5M", equity: float = 100000.0,
             risk_pct: float = 1.0):
        self.calls.append(("desk", ticker, timeframe, equity, risk_pct))
        if self.error:
            raise self.error
        return {
            "ticker": ticker,
            "timeframe": timeframe,
            "alerts": [
                {
                    "alert_type": "BUY WATCH",
                    "timeframe": "1m",
                    "reason": "watch",
                    "dedupe_key": f"{ticker}|BUY WATCH|1m|long|100|95",
                    "entry": 100.0,
                    "stop_loss": 95.0,
                }
            ],
            "last_candle_price": {"price": 100.0},
        }

    def chat(self, ticker: str, *, timeframe: str, question: str):
        self.calls.append(("chat", ticker, timeframe, question))
        if self.error:
            raise self.error
        return {"answer": "grounded answer", "facts": [], "unavailable": []}


def _use_service(client, service) -> None:
    app.dependency_overrides[routes.get_analysis_service] = lambda: service


def test_analysis_endpoint_returns_payload_and_normalizes_ticker(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    response = client.get("/api/analysis/aapl")
    assert response.status_code == 200
    assert response.json()["ticker"] == "AAPL"
    assert service.calls[0][0] == "analyze"


def test_analysis_rejects_invalid_ticker(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    response = client.get("/api/analysis/bad ticker")
    assert response.status_code == 400
    assert service.calls == []


def test_analysis_maps_provider_unavailable_to_503(client) -> None:
    _use_service(client, FakeAnalysisService(error=MarketDataUnavailable("no data")))
    response = client.get("/api/analysis/AAPL")
    assert response.status_code == 503
    assert "no data" in response.json()["detail"]


def test_analysis_maps_expired_token_to_401(client) -> None:
    _use_service(client, FakeAnalysisService(error=UpstoxAuthError("expired")))
    response = client.get("/api/analysis/AAPL")
    assert response.status_code == 401
    assert "authentication required" in response.json()["detail"].lower()


def test_analysis_maps_unknown_failure_to_502(client) -> None:
    _use_service(client, FakeAnalysisService(error=RuntimeError("boom")))
    response = client.get("/api/analysis/AAPL")
    assert response.status_code == 502


def test_candles_endpoint_passes_timeframe(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    response = client.get("/api/candles/AAPL?timeframe=30M&limit=50")
    assert response.status_code == 200
    assert response.json()["timeframe"] == "30M"
    assert service.calls[0] == ("candles", "AAPL", "30M", 50)


def test_validation_endpoint_normalizes_and_passes_parameters(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    response = client.get("/api/validation/aapl?timeframe=1D&equity=250000&risk_pct=1.5")
    assert response.status_code == 200
    assert response.json()["ticker"] == "AAPL"
    assert service.calls[0] == ("validation", "AAPL", "1D", 250000.0, 1.5, None)


def test_validation_rejects_unknown_timeframe(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    response = client.get("/api/validation/AAPL?timeframe=7M")
    assert response.status_code == 400
    assert service.calls == []


def test_desk_persists_alerts_and_records_outcome(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    response = client.get("/api/desk/aapl?timeframe=5M")
    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "AAPL"
    assert body["alerts_persisted"]["created"] == 1
    assert body["paper"]["account"]["mode"] == "paper"

    alerts = client.get("/api/agent/alerts?ticker=AAPL").json()["items"]
    assert len(alerts) == 1
    alert_id = alerts[0]["id"]
    outcome = client.post(
        f"/api/agent/alerts/{alert_id}/outcome",
        json={"outcome": "target_2_hit", "price": 110.0},
    )
    assert outcome.status_code == 200
    assert outcome.json()["status"] == "completed"


def test_desk_does_not_fail_when_alert_keys_collide(client) -> None:
    class CollidingDesk(FakeAnalysisService):
        def desk(self, ticker: str, *, timeframe: str = "5M", equity: float = 100000.0,
                 risk_pct: float = 1.0):
            base = "X|POSSIBLE BEAR TRAP|1m|None|None|None"
            return {
                "ticker": ticker,
                "timeframe": timeframe,
                "alerts": [
                    {"alert_type": "POSSIBLE BEAR TRAP", "timeframe": "1m", "reason": "event A", "dedupe_key": base},
                    {"alert_type": "POSSIBLE BEAR TRAP", "timeframe": "1m", "reason": "event B", "dedupe_key": base},
                ],
                "last_candle_price": {"price": 100.0},
            }

    _use_service(client, CollidingDesk())
    response = client.get("/api/desk/AAPL?timeframe=5M")
    assert response.status_code == 200
    assert response.json()["alerts_persisted"]["created"] == 2


def test_news_and_chat_endpoints(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    news = client.get("/api/news")
    assert news.status_code == 200
    assert news.json()["status"] == "UNAVAILABLE"
    chat = client.post(
        "/api/assistant/chat",
        json={"ticker": "aapl", "timeframe": "5M", "question": "What is the trend?"},
    )
    assert chat.status_code == 200
    assert chat.json()["answer"] == "grounded answer"
    assert service.calls[-1] == ("chat", "AAPL", "5M", "What is the trend?")


def test_candles_rejects_unknown_timeframe(client) -> None:
    _use_service(client, FakeAnalysisService())
    response = client.get("/api/candles/AAPL?timeframe=7M")
    assert response.status_code == 400


def test_scanner_endpoint_returns_scan(client, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_service(client, FakeAnalysisService())
    monkeypatch.setattr(
        routes,
        "scan_nifty50",
        lambda service, **kwargs: {"items": [{"symbol": "RELIANCE"}], "scanned": 1},
    )
    response = client.get("/api/scanner?limit=5")
    assert response.status_code == 200
    assert response.json()["scanned"] == 1


def test_scanner_universe_failure_is_503(client, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_service(client, FakeAnalysisService())

    def boom(service, **kwargs):
        raise UniverseUnavailable("NSE unreachable")

    monkeypatch.setattr(routes, "scan_nifty50", boom)
    response = client.get("/api/scanner")
    assert response.status_code == 503


def test_universe_endpoint(client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        routes,
        "fetch_nifty50",
        lambda: {"count": 50, "symbols": ["RELIANCE"], "source": "nse"},
    )
    response = client.get("/api/universe/nifty50")
    assert response.status_code == 200
    assert response.json()["count"] == 50


def test_backtest_endpoint(client) -> None:
    service = FakeAnalysisService()
    _use_service(client, service)
    response = client.get("/api/backtest/RELIANCE.NS")
    assert response.status_code == 200
    assert response.json()["ticker"] == "RELIANCE.NS"


def test_paper_account_defaults_to_paper_mode(client) -> None:
    response = client.get("/api/paper/account")
    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "paper"
    assert payload["real_money"] is False
    assert payload["equity"] == pytest.approx(100_000.0)


def test_paper_order_lifecycle_via_api(client) -> None:
    reset = client.post("/api/paper/account", json={"initial_capital": 500_000, "enforce_session": False})
    assert reset.status_code == 200

    order = client.post(
        "/api/paper/orders",
        json={
            "ticker": "RELIANCE.NS",
            "side": "BUY",
            "entry_price": 100.0,
            "stop_loss": 95.0,
            "target_1": 107.5,
            "quantity": 100,
            "setup_type": "breakout",
        },
    )
    assert order.status_code == 200
    trade = order.json()["trade"]
    assert trade["quantity"] == 100
    assert trade["status"] == "open"

    trades = client.get("/api/paper/trades?status=open")
    assert trades.status_code == 200
    assert len(trades.json()["items"]) == 1

    closed = client.post(
        f"/api/paper/trades/{trade['id']}/close", json={"price": 110.0, "reason": "target_1"}
    )
    assert closed.status_code == 200
    assert closed.json()["trade"]["pnl"] == pytest.approx(1000.0)

    journal = client.get("/api/paper/journal")
    assert journal.status_code == 200
    assert journal.json()["items"]


def test_paper_order_risk_rejection_returns_rule(client) -> None:
    client.post("/api/paper/account", json={"enforce_session": False})
    response = client.post(
        "/api/paper/orders",
        json={
            "ticker": "RELIANCE.NS",
            "side": "BUY",
            "entry_price": 100.0,
            "stop_loss": 95.0,
            "target_1": 101.0,
        },
    )
    assert response.status_code == 422
    assert "min_risk_reward" in response.json()["detail"]


def test_paper_mark_to_market_closes_at_stop(client) -> None:
    client.post("/api/paper/account", json={"enforce_session": False})
    order = client.post(
        "/api/paper/orders",
        json={
            "ticker": "TCS.NS",
            "side": "BUY",
            "entry_price": 100.0,
            "stop_loss": 95.0,
            "target_1": 107.5,
            "quantity": 10,
        },
    ).json()
    marked = client.post(f"/api/paper/trades/{order['trade']['id']}/mark", json={"price": 94.0})
    assert marked.status_code == 200
    assert marked.json()["event"] == "stop_loss"


def test_paper_close_unknown_trade_is_404(client) -> None:
    response = client.post("/api/paper/trades/9999/close", json={"price": 100.0})
    assert response.status_code == 404


def test_risk_config_exposes_limits(client) -> None:
    response = client.get("/api/risk/config")
    assert response.status_code == 200
    payload = response.json()
    assert payload["real_money_execution"] is False
    assert payload["limits"]["risk_per_trade_pct"] == 1.0
    assert payload["rules"]
