"""Market structure and long-term regime tests."""

from __future__ import annotations

import pandas as pd

from app.services.analysis.structure import (
    detect_breakout,
    find_swings,
    structure_state,
    support_resistance,
    volume_trend,
)
from app.services.analysis.timeframes import build_frames
from app.services.analysis.trend import analyze_long_term, analyze_timeframe, score_to_regime
from tests.analysis_fixtures import make_frame


def _zigzag() -> pd.DataFrame:
    """Series with clear higher highs and higher lows (40 bars, two swings each)."""
    closes: list[float] = []
    value = 100.0
    for target, steps in ((108.0, 8), (104.0, 8), (116.0, 8), (110.0, 8), (122.0, 8)):
        step = (target - value) / steps
        for _ in range(steps):
            value += step
            closes.append(value)
    frame = make_frame(len(closes), freq="D")
    frame["close"] = closes
    frame["open"] = [value - 0.05 for value in closes]
    frame["high"] = [value + 0.2 for value in closes]
    frame["low"] = [value - 0.2 for value in closes]
    return frame


def test_find_swings_finds_pivots() -> None:
    swings = find_swings(_zigzag(), left=1, right=1)
    assert len(swings["highs"]) >= 2
    assert len(swings["lows"]) >= 2


def test_structure_reports_higher_highs_and_lows() -> None:
    state = structure_state(_zigzag())
    assert state["trend"] == "up"
    assert state["higher_highs"] is True
    assert state["higher_lows"] is True
    assert "higher lows" in state["label"].lower()


def test_support_resistance_marks_levels_relative_to_price() -> None:
    frame = _zigzag()
    levels = support_resistance(frame)
    assert levels["levels"]
    assert isinstance(levels["supports"], list)
    assert isinstance(levels["resistances"], list)
    assert all(level["touches"] >= 1 for level in levels["levels"])


def test_breakout_detects_close_above_prior_high_with_volume() -> None:
    frame = make_frame(80, step=0.01)
    last = frame.index[-1]
    frame.loc[last, "close"] = float(frame["high"].iloc[-21:-1].max()) + 5.0
    frame.loc[last, "high"] = frame.loc[last, "close"] + 0.2
    frame.loc[last, "volume"] = float(frame["volume"].iloc[-21:-1].mean()) * 3.0
    result = detect_breakout(frame, lookback=20)
    assert result["status"] == "ok"
    assert result["direction"] == "up"
    assert result["volume_confirmed"] is True


def test_volume_trend_marks_expansion() -> None:
    frame = make_frame(100)
    frame.loc[frame.index[-10:], "volume"] = 50_000.0
    trend = volume_trend(frame)
    assert trend["trend"] == "expanding"
    assert trend["volume_ratio"] > 1.0


def test_regime_mapping_boundaries() -> None:
    assert score_to_regime(75) == "strong_bullish"
    assert score_to_regime(30) == "weak_bullish"
    assert score_to_regime(0) == "sideways"
    assert score_to_regime(-30) == "weak_bearish"
    assert score_to_regime(-75) == "strong_bearish"


def test_daily_uptrend_scores_bullish() -> None:
    analysis = analyze_timeframe("1D", make_frame(320, freq="D", step=0.4, wobble=0.6))
    assert analysis["status"] == "ok"
    assert analysis["score"] > 0
    assert analysis["regime"] in {"weak_bullish", "strong_bullish"}
    assert analysis["indicators"]["rsi14"] is not None


def test_daily_downtrend_scores_bearish() -> None:
    analysis = analyze_timeframe("1D", make_frame(320, freq="D", start=300.0, step=-0.5, wobble=0.6))
    assert analysis["status"] == "ok"
    assert analysis["score"] < 0
    assert analysis["regime"] in {"weak_bearish", "strong_bearish"}


def test_insufficient_history_is_reported_not_guessed() -> None:
    analysis = analyze_timeframe("1D", make_frame(10, freq="D"))
    assert analysis["status"] == "insufficient_data"
    assert analysis["regime"] is None


def test_long_term_combines_timeframes_with_weights() -> None:
    daily = make_frame(500, freq="D", step=0.3, wobble=0.6)
    frames = build_frames(daily=daily, five_minute=make_frame(100), one_minute=None)
    result = analyze_long_term(frames)
    assert result["overall"]["status"] == "ok"
    assert result["overall"]["regime"] in {"weak_bullish", "strong_bullish"}
    assert result["timeframes"]["1D"]["status"] == "ok"


def test_long_term_marks_yearly_limited_history() -> None:
    daily = make_frame(900, freq="D")
    frames = build_frames(daily=daily, five_minute=make_frame(100), one_minute=None)
    result = analyze_long_term(frames)
    yearly = result["timeframes"]["1Y"]
    assert yearly["status"] == "ok"
    assert yearly["limited_history"] is True
    assert yearly["score"] is not None


def test_analyze_long_term_without_usable_data() -> None:
    result = analyze_long_term({"1D": make_frame(5, freq="D")})
    assert result["overall"]["status"] == "insufficient_data"
    assert result["overall"]["score"] is None
