"""Tests for the AI desk: forecast, news, assistant, alerts and agent layers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services.analysis.agent_plan import build_agent_plan
from app.services.analysis.alert_manager import (
    list_alerts,
    record_outcome,
    sync_alerts,
)
from app.services.analysis.assistant import answer_question
from app.services.analysis.forecast import forecast_15m
from app.services.analysis.mtf_agents import (
    confluence_panel,
    detect_traps,
    execution_agent,
    higher_timeframe_agent,
    intraday_agent,
)
from app.services.analysis.news import (
    HIGH,
    MARKET_IN,
    MARKET_US,
    NEGATIVE,
    POSITIVE,
    classify_news,
    dedupe_news,
    fetch_news,
    parse_rss,
)

from tests.analysis_fixtures import make_frame

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Feed</title>
<item><title>Nifty surges to record high</title><link>https://example.com/a</link>
<pubDate>Mon, 14 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>RBI holds repo rate</title><link>https://example.com/b</link>
<pubDate>Mon, 14 Dec 2026 08:00:00 GMT</pubDate></item>
</channel></rss>"""


# ---------------------------------------------------------------------------
# Forecast
# ---------------------------------------------------------------------------
def test_forecast_ignores_forming_candle_and_reports_no_confidence() -> None:
    now = datetime.now(UTC)
    frame = make_frame(200, freq="5min", step=0.1, wobble=0.2, end=now - timedelta(minutes=1))
    first = forecast_15m({"5M": frame}, symbol="TEST", now=now)
    assert first["status"] == "ok"
    assert first["confidence"] is None
    assert first["confidence_status"] == "uncalibrated"

    tampered = frame.copy()
    last = len(tampered) - 1
    tampered.loc[last, ["open", "high", "low", "close"]] = [100_000.0, 100_001.0, 99_999.0, 100_000.0]
    second = forecast_15m({"5M": tampered}, symbol="TEST", now=now)
    assert second["score"] == first["score"]
    assert second["direction"] == first["direction"]
    assert second["expected_range"] == first["expected_range"]


def test_forecast_unavailable_without_enough_data() -> None:
    now = datetime.now(UTC)
    result = forecast_15m({"5M": make_frame(10)}, symbol="TEST", now=now)
    assert result["status"] == "unavailable"
    assert "reason" in result


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------
def test_news_classification_market_and_impact() -> None:
    indian = classify_news("NSE Nifty surges to record high as RBI holds repo rate")
    assert indian["market"] == MARKET_IN
    assert indian["impact"] == HIGH
    assert indian["sentiment"] == POSITIVE
    us = classify_news("Dow plunges after Fed signals rate hike")
    assert us["market"] == MARKET_US
    assert us["sentiment"] == NEGATIVE
    assert us["impact"] == HIGH


def test_news_dedupe_and_rss_parsing() -> None:
    now = datetime.now(UTC)
    a = {"headline": "Same story", "url": "https://x/1", "published_at": now.isoformat()}
    b = {"headline": "Same story", "url": "https://x/2", "published_at": now.isoformat()}
    c = {"headline": "Other story", "url": "https://x/1", "published_at": now.isoformat()}
    assert len(dedupe_news([a, b, c])) == 1
    items = parse_rss(RSS, source="example.com", now=now)
    assert len(items) == 2
    assert {item["headline"] for item in items} == {"Nifty surges to record high", "RBI holds repo rate"}
    assert all(item["url"] for item in items)


def test_news_unavailable_never_invents_headlines() -> None:
    result = fetch_news(feeds=[])
    assert result["status"] == "UNAVAILABLE"
    assert result["items"] == []
    assert "No news sources" in result["reason"]


# ---------------------------------------------------------------------------
# Assistant
# ---------------------------------------------------------------------------
def _context() -> dict:
    return {
        "ticker": "TEST",
        "timeframe": "5M",
        "price": 25_000.0,
        "analysis": {
            "decision": {
                "decision": "NO TRADE",
                "direction": None,
                "levels": None,
                "confluence_score": 0,
                "reasons_against": ["Risk/reward 1.20 below minimum 2.0."],
                "gates": [{"gate": "setup", "status": "failed", "detail": "No valid setup."}],
            },
            "long_term": {"timeframes": {"1D": {"levels": [{"price": 24_500.0, "kind": "support"}]}}},
        },
        "forecast": {
            "status": "ok",
            "direction": "neutral",
            "score": 0,
            "base_close": 25_000.0,
            "expected_range": {"low": 24_900.0, "high": 25_100.0},
            "supporting_evidence": [],
            "opposing_evidence": [],
            "invalidation": "A close outside the range changes the picture.",
        },
        "news": {"status": "UNAVAILABLE", "items": []},
        "traps": [],
        "validation": {"regime": {"adx": 22.0, "plus_di": 18.0, "minus_di": 20.0, "regime_label": "Transition", "trend_direction": "mixed"}},
    }


def test_assistant_answers_from_context_and_discloses_missing_news() -> None:
    forecast = answer_question("What is the 15-minute forecast?", context=_context())
    assert forecast["intent"] == "forecast"
    assert "15-minute" in forecast["answer"]
    assert forecast["annotations"]
    news = answer_question("What US news is affecting the market?", context=_context())
    assert "unavailable" in news["answer"].lower()
    assert "news feed" in news["unavailable"]


def test_assistant_explains_rejection_from_gates() -> None:
    result = answer_question("Why did the AI reject this trade?", context=_context())
    assert result["intent"] == "rejection"
    assert any("Risk/reward" in fact for fact in result["facts"])
    assert any("setup" in fact for fact in result["facts"])


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------
def test_agent_plan_watch_has_levels_and_is_not_a_signal() -> None:
    frame = make_frame(200, freq="5min", step=0.1, wobble=0.2)
    decision = {
        "decision": "NO TRADE",
        "direction": None,
        "levels": None,
        "gates": [{"gate": "setup", "status": "failed", "detail": "No valid 5m setup."}],
        "reasons_against": ["No valid 5m setup with acceptable risk/reward."],
        "setup": None,
    }
    plan = build_agent_plan(
        ticker="TEST",
        timeframe="5M",
        frame_5m=frame,
        decision=decision,
        higher_timeframe_regime="weak_bullish",
        intraday={"timeframes": {"5M": {"structure": {"trend": "up"}}}},
        equity=100_000,
        risk_pct=1,
        market_open=True,
    )
    assert plan["status"] == "WATCH"
    assert plan["not_a_signal"] is True
    assert plan["direction"] == "long"
    assert plan["stop_loss"] < plan["entry"] < plan["target_1"] < plan["target_2"]
    assert plan["risk_reward_t1"] == 1.5
    assert plan["missing_conditions"]
    assert plan["position_sizing"]["available"] is True


def test_agent_plan_uses_confirmed_decision_levels() -> None:
    decision = {
        "decision": "BUY",
        "direction": "long",
        "levels": {
            "entry": 100,
            "entry_zone": [99.5, 100.5],
            "stop_loss": 95,
            "target_1": 107.5,
            "target_2": 112.5,
            "risk_reward": 1.5,
        },
        "gates": [],
        "reasons_against": [],
        "setup": {"setup_type": "breakout"},
        "invalidation": "close below 95",
    }
    plan = build_agent_plan(
        ticker="TEST",
        timeframe="5M",
        frame_5m=None,
        decision=decision,
        higher_timeframe_regime="strong_bullish",
        intraday={},
        equity=100_000,
        risk_pct=1,
        market_open=True,
    )
    assert plan["status"] == "CONFIRMED"
    assert plan["not_a_signal"] is False
    assert plan["entry"] == 100
    assert plan["stop_loss"] == 95


def test_agent_plan_without_direction_is_no_trade() -> None:
    plan = build_agent_plan(
        ticker="TEST",
        timeframe="5M",
        frame_5m=make_frame(200, step=0.0, wobble=0.2),
        decision={"decision": "NO TRADE", "direction": None, "levels": None, "gates": [], "reasons_against": []},
        higher_timeframe_regime=None,
        intraday={"timeframes": {"5M": {"structure": {"trend": "unknown"}}}},
    )
    assert plan["status"] == "NO_TRADE"
    assert plan["entry"] is None


def test_alert_dedupe_and_terminal_outcome(test_db_session) -> None:
    db = test_db_session
    candidates = [
        {
            "alert_type": "BUY WATCH",
            "timeframe": "1m",
            "entry": 100.0,
            "stop_loss": 95.0,
            "reason": "watch",
            "dedupe_key": "TEST|BUY WATCH|1m|long|100|95",
        }
    ]
    first = sync_alerts(db, ticker="TEST", alerts=candidates)
    assert first["created"] == 1
    second = sync_alerts(db, ticker="TEST", alerts=candidates)
    assert second["created"] == 0
    assert second["unchanged"] == 1
    assert len(list_alerts(db, ticker="TEST")) == 1

    alert_id = second["items"][0]["id"]
    outcome = record_outcome(db, alert_id=alert_id, outcome="target_2_hit", price=110.0)
    assert outcome["status"] == "completed"
    with pytest.raises(ValueError):
        record_outcome(db, alert_id=alert_id, outcome="stop_loss_hit")
    with pytest.raises(ValueError):
        record_outcome(db, alert_id=alert_id, outcome="made_up")


def test_alert_sync_separates_distinct_events_with_the_same_base_key(test_db_session) -> None:
    db = test_db_session
    base = "TEST|POSSIBLE BEAR TRAP|1m|None|None|None"
    alerts = [
        {
            "alert_type": "POSSIBLE BEAR TRAP",
            "timeframe": "1m",
            "reason": "Low 100 traded below 99 but closed above.",
            "price_level": 99.0,
            "dedupe_key": base,
        },
        {
            "alert_type": "POSSIBLE BEAR TRAP",
            "timeframe": "1m",
            "reason": "Low 98 traded below 97 but closed above.",
            "price_level": 97.0,
            "dedupe_key": base,
        },
    ]
    first = sync_alerts(db, ticker="TEST", alerts=alerts)
    assert first["created"] == 2
    second = sync_alerts(db, ticker="TEST", alerts=alerts)
    assert second["created"] == 0
    assert second["unchanged"] == 2
    assert len(list_alerts(db, ticker="TEST")) == 2

    # The same candidate twice in one batch must not raise an IntegrityError.
    identical = [alerts[0], dict(alerts[0])]
    third = sync_alerts(db, ticker="TEST", alerts=identical)
    assert third["created"] == 0
    assert len(list_alerts(db, ticker="TEST")) == 2


# ---------------------------------------------------------------------------
# Agent layers
# ---------------------------------------------------------------------------
def test_trap_detection_is_labelled_possible_and_evidence_based() -> None:
    frame = make_frame(60, freq="5min", step=0.0, wobble=0.5)
    index = len(frame) - 3
    frame.loc[index, ["open", "high", "low", "close"]] = [100.0, 105.0, 99.0, 99.5]
    traps = detect_traps(frame)
    bull = [trap for trap in traps if trap["trap_type"] == "bull_trap"]
    assert bull
    assert bull[0]["is_inference"] is True
    assert "intentions" in bull[0]["intent_note"]
    assert bull[0]["evidence"]


def test_agent_layers_never_let_one_minute_override_no_trade() -> None:
    now = datetime.now(UTC)
    frames = {
        "1D": make_frame(260, freq="D", step=0.5, wobble=0.3, end=now - timedelta(minutes=1)),
        "1W": make_frame(120, freq="W", step=2.0, wobble=1.0, end=now - timedelta(minutes=1)),
        "1MO": make_frame(40, freq="30D", step=5.0, wobble=2.0, end=now - timedelta(minutes=1)),
        "15M": make_frame(120, freq="15min", step=0.1, wobble=0.2, end=now - timedelta(minutes=1)),
        "5M": make_frame(120, freq="5min", step=0.1, wobble=0.2, end=now - timedelta(minutes=1)),
        "1MIN": make_frame(120, freq="1min", step=0.1, wobble=0.2, end=now - timedelta(minutes=1)),
    }
    htf = higher_timeframe_agent(frames)
    intraday = intraday_agent(frames)
    decision = {
        "decision": "NO TRADE",
        "direction": None,
        "levels": None,
        "reasons_against": ["conflicting evidence"],
        "confluence_score": 0,
        "invalidation": None,
    }
    execution = execution_agent(
        frames["1MIN"],
        ticker="TEST",
        decision=decision,
        htf=htf,
        intraday=intraday,
        risk={"capital": 100_000.0, "risk_per_trade_pct": 1.0, "min_risk_reward": 2.0},
    )
    assert execution["alerts"]
    assert execution["alerts"][0]["alert_type"] == "NO TRADE"
    assert execution["alerts"][0]["dedupe_key"]
    confluence = confluence_panel(
        htf=htf, intraday=intraday, execution=execution, decision=decision
    )
    assert confluence["one_minute_can_override"] is False
    assert confluence["final_state"] == "NO TRADE"
