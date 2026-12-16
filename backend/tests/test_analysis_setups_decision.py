"""5-minute setup and central decision-engine tests."""

from __future__ import annotations

import pandas as pd

from app.services.analysis.decision import BUY, NO_TRADE, SELL, WAIT, decide
from app.services.analysis.setups import identify_setups
from tests.analysis_fixtures import make_frame


def _breakout_frame() -> pd.DataFrame:
    frame = make_frame(120, step=0.2, wobble=0.15)
    prior_high = float(frame["high"].iloc[-21:-1].max())
    last = frame.index[-1]
    frame.loc[last, "close"] = prior_high + 1.0
    frame.loc[last, "high"] = prior_high + 1.25
    frame.loc[last, "open"] = prior_high + 0.1
    frame.loc[last, "low"] = prior_high + 0.05
    frame.loc[last, "volume"] = float(frame["volume"].iloc[-21:-1].mean()) * 3.0
    return frame


def test_breakout_produces_long_setup_with_risk_levels() -> None:
    result = identify_setups(_breakout_frame())
    assert result["available"] is True
    setup = result["best"]
    assert setup is not None
    assert setup["direction"] == "long"
    assert setup["stop_loss"] < setup["entry"] < setup["target_1"] < setup["target_2"]
    assert setup["risk_reward"] >= 1.5
    assert setup["risk_per_share"] > 0
    assert len(setup["entry_zone"]) == 2
    assert setup["invalidation"]
    assert setup["expires_at"]


def test_minimum_risk_reward_rejects_unacceptable_setups() -> None:
    result = identify_setups(_breakout_frame(), min_rr=1.6)
    assert result["available"] is True
    assert result["best"] is None
    assert "risk/reward" in result["reason"].lower()


def test_insufficient_bars_are_reported() -> None:
    result = identify_setups(make_frame(30))
    assert result["available"] is False
    assert "at least" in result["reason"].lower()


# --- decision engine -------------------------------------------------------

SETUP = {
    "setup_type": "20-bar breakout with volume expansion",
    "direction": "long",
    "entry": 124.75,
    "entry_zone": [124.56, 124.94],
    "stop_loss": 123.45,
    "target_1": 126.7,
    "target_2": 128.0,
    "risk_per_share": 1.3,
    "risk_reward": 1.5,
    "atr14": 0.6,
    "setup_quality": 80,
    "volume_ratio": 2.4,
    "invalidation": "Close below 123.45",
    "expires_at": "2026-01-05T10:30:00+00:00",
}


def _long_term(daily: str = "strong_bullish", weekly: str = "weak_bullish") -> dict:
    return {
        "timeframes": {
            "1D": {"status": "ok", "regime": daily, "score": 70},
            "1W": {"status": "ok", "regime": weekly, "score": 40},
            "1MO": {"status": "ok", "regime": "weak_bullish", "score": 30},
            "1Y": {"status": "ok", "regime": "weak_bullish", "score": 25},
        },
        "overall": {"status": "ok", "regime": "strong_bullish", "score": 60},
    }


def _hourly(status: str = "confirmed", direction: str = "bullish") -> dict:
    return {
        "status": "ok",
        "regime": "weak_bullish",
        "structure": {"trend": "up"},
        "patterns": [
            {
                "name": "Morning Star",
                "direction": direction,
                "confirmation_status": status,
                "context_ok": True,
            }
        ],
    }


def _dependency(label: str = "inline", available: bool = True) -> dict:
    return {
        "overall": {
            "available": available,
            "relative_label": label,
            "relative_strength_pct": 0.4,
            "correlation_strength": "moderate",
            "trend_aligned_timeframes": 2,
            "reason": "No benchmark data.",
        }
    }


def _execution(bias: str = "bullish") -> dict:
    return {"status": "ok", "bias": bias, "detail": "EMA9 above EMA21"}


def _decide(**overrides):
    kwargs = {
        "ticker": "RELIANCE.NS",
        "price": 124.75,
        "data_quality": {"ok": True, "issues": []},
        "long_term": _long_term(),
        "hourly": _hourly(),
        "dependency": _dependency(),
        "setups": {"available": True, "best": SETUP},
        "execution": _execution(),
        "min_rr": 1.5,
    }
    kwargs.update(overrides)
    return decide(**kwargs)


def test_full_alignment_produces_buy_with_levels() -> None:
    result = _decide()
    assert result["decision"] == BUY
    assert result["direction"] == "long"
    assert result["confidence"] is None
    assert result["confidence_status"] == "uncalibrated"
    assert 0 < result["confluence_score"] <= 100
    assert result["levels"]["stop_loss"] < result["levels"]["entry"] < result["levels"]["target_1"]
    assert result["reasons_for"]
    assert all(gate["status"] in {"passed", "failed", "waived"} for gate in result["gates"])


def test_missing_data_forces_no_trade() -> None:
    result = _decide(
        data_quality={
            "ok": False,
            "issues": ["5m data is missing.", "NIFTY 50 benchmark data is unavailable."],
        }
    )
    assert result["decision"] == NO_TRADE
    assert result["levels"] is None
    assert result["gates"][0]["gate"] == "data_quality"


def test_no_setup_forces_no_trade() -> None:
    result = _decide(setups={"available": True, "best": None, "reason": "No valid 5m setup."})
    assert result["decision"] == NO_TRADE
    assert any("no valid 5m setup" in reason.lower() for reason in result["reasons_against"])


def test_strong_opposite_daily_trend_rejects_long_setup() -> None:
    result = _decide(long_term=_long_term(daily="strong_bearish", weekly="weak_bearish"))
    assert result["decision"] == NO_TRADE
    assert any("strong opposition" in reason.lower() for reason in result["reasons_against"])


def test_conflicting_hourly_pattern_forces_wait() -> None:
    result = _decide(hourly=_hourly(direction="bearish"))
    assert result["decision"] == WAIT


def test_provisional_pattern_is_not_actionable() -> None:
    result = _decide(hourly=_hourly(status="provisional"))
    assert result["decision"] == WAIT


def test_opposing_relative_strength_forces_wait() -> None:
    result = _decide(dependency=_dependency(label="underperforming"))
    assert result["decision"] == WAIT


def test_missing_benchmark_forces_no_actionable_signal() -> None:
    result = _decide(dependency=_dependency(available=False))
    assert result["decision"] == NO_TRADE
    assert any("dependency" in reason.lower() for reason in result["reasons_against"])


def test_opposing_execution_momentum_delays_entry() -> None:
    result = _decide(execution=_execution(bias="bearish"))
    assert result["decision"] == WAIT


def test_bearish_alignment_produces_sell() -> None:
    short_setup = {
        **SETUP,
        "direction": "short",
        "entry": 100.0,
        "stop_loss": 101.3,
        "target_1": 98.05,
        "target_2": 96.75,
    }
    result = _decide(
        long_term=_long_term(daily="strong_bearish", weekly="weak_bearish"),
        hourly=_hourly(direction="bearish"),
        dependency=_dependency(label="underperforming"),
        execution=_execution(bias="bearish"),
        setups={"available": True, "best": short_setup},
        price=100.0,
    )
    assert result["decision"] == SELL
    assert result["direction"] == "short"


def test_risk_reward_below_minimum_forces_no_trade() -> None:
    result = _decide(setups={"available": True, "best": {**SETUP, "risk_reward": 1.2}})
    assert result["decision"] == NO_TRADE


def test_engine_data_quality_marks_stale_and_missing_frames() -> None:
    from datetime import UTC, datetime, timedelta

    from app.services.analysis.engine import data_quality_report

    stale = make_frame(80)
    stale["timestamp"] = stale["timestamp"] - timedelta(hours=5)
    report = data_quality_report(
        {"1D": make_frame(300, freq="D"), "5M": stale},
        now=datetime.now(UTC),
        market_open=True,
        benchmark_frames=None,
    )
    assert report["ok"] is False
    assert any("1H" in issue or "5m" in issue for issue in report["issues"])
    assert report["timeframes"]["5M"]["stale"] is True
