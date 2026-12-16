"""End-to-end engine payload tests on synthetic frames (no network)."""

from __future__ import annotations

import pandas as pd

from app.services.analysis.engine import build_analysis, build_frames_from_raw
from tests.analysis_fixtures import make_frame


def _full_frames(*, step: float = 0.3):
    return build_frames_from_raw(
        daily=make_frame(900, freq="D", step=step, wobble=0.6),
        five_minute=make_frame(800, step=step * 0.1, wobble=0.1),
        one_minute=make_frame(240, freq="1min", step=0.01, wobble=0.02),
    )


def test_payload_contains_all_nine_timeframes_and_one_decision() -> None:
    frames = _full_frames()
    benchmark = _full_frames(step=0.2)
    payload = build_analysis(
        "RELIANCE.NS",
        frames=frames,
        benchmark_frames=benchmark,
        market_open=True,
        source_meta={"provider": "synthetic"},
    )
    assert set(payload["timeframes"]) == {"1Y", "1MO", "1W", "1D", "1H", "30M", "15M", "5M", "1MIN"}
    decision = payload["decision"]
    assert decision["decision"] in {"BUY", "SELL", "WAIT", "NO TRADE"}
    assert decision["confidence"] is None
    assert decision["confidence_status"] == "uncalibrated"
    assert decision["gates"]
    assert payload["disclaimer"]
    assert payload["dependency"]["overall"]["available"] is True
    for key in ("1Y", "1MO", "1W", "1D"):
        assert payload["long_term"]["timeframes"][key]["status"] == "ok"


def test_missing_intraday_data_forces_no_trade_but_still_reports() -> None:
    daily = make_frame(500, freq="D", step=0.3, wobble=0.6)
    frames = build_frames_from_raw(daily=daily, five_minute=None, one_minute=None)
    payload = build_analysis(
        "RELIANCE.NS", frames=frames, benchmark_frames=None, market_open=True
    )
    assert payload["decision"]["decision"] == "NO TRADE"
    assert payload["data_quality"]["ok"] is False
    assert payload["data_quality"]["issues"]
    assert payload["timeframes"]["5M"]["status"] == "missing"


def test_stale_data_is_labelled_and_blocks_actionable_decisions() -> None:
    daily = make_frame(500, freq="D", step=0.3)
    five = make_frame(300)
    five["timestamp"] = five["timestamp"] - pd.Timedelta(hours=6)
    frames = build_frames_from_raw(daily=daily, five_minute=five, one_minute=None)
    payload = build_analysis(
        "RELIANCE.NS", frames=frames, benchmark_frames=None, market_open=True
    )
    assert payload["data_quality"]["timeframes"]["5M"]["stale"] is True
    assert payload["decision"]["decision"] == "NO TRADE"


def test_levels_are_consistent_when_actionable() -> None:
    frames = _full_frames(step=0.2)
    benchmark = _full_frames(step=0.2)
    payload = build_analysis(
        "RELIANCE.NS", frames=frames, benchmark_frames=benchmark, market_open=True
    )
    decision = payload["decision"]
    if decision["decision"] in {"BUY", "SELL"}:
        levels = decision["levels"]
        assert levels is not None
        if decision["direction"] == "long":
            assert levels["stop_loss"] < levels["entry"] < levels["target_1"]
        else:
            assert levels["stop_loss"] > levels["entry"] > levels["target_1"]
    else:
        assert decision["decision"] in {"WAIT", "NO TRADE"}
