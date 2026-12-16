"""Validation tests for the rules-based trading system (deterministic data only)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.services.analysis.data_quality import (
    INCOMPLETE,
    LIVE,
    STALE,
    assess_candles,
)
from app.services.analysis.engine_backtest import EngineBacktestConfig, run_engine_backtest
from app.services.analysis.position_sizing import (
    ContractSpec,
    open_portfolio_risk,
    risk_parity,
    size_option_position,
    size_position,
)
from app.services.analysis.trading_system import (
    BUY_CANDIDATE,
    DATA_UNAVAILABLE,
    NO_TRADE,
    RANGING,
    TRENDING,
    bollinger_bands,
    classify_adx,
    confirm_two_of_three,
    evaluate_signal,
    market_regime,
    mean_reversion_signal,
    momentum_breakout_signal,
    on_balance_volume,
    reward_to_risk,
    stop_and_exit_plan,
    turtle_system,
    z_score,
)


def make_frame(
    rows: int,
    *,
    freq: str = "5min",
    start: float = 100.0,
    step: float = 0.05,
    volume: float = 10_000.0,
    end: datetime | None = None,
    wobble: float = 0.15,
) -> pd.DataFrame:
    end = end or (datetime.now(UTC) - timedelta(minutes=1))
    timestamps = pd.date_range(end=end, periods=rows, freq=freq)
    close = np.array([start + step * i for i in range(rows)])
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - step / 2,
            "high": close + wobble,
            "low": close - wobble,
            "close": close,
            "volume": np.full(rows, volume),
        }
    )


# ---------------------------------------------------------------------------
# Indicators and regime
# ---------------------------------------------------------------------------
def test_regime_thresholds_are_not_forced() -> None:
    assert classify_adx(26.0)["classification"] == TRENDING
    assert classify_adx(19.9)["classification"] == RANGING
    transition = classify_adx(22.0)
    assert transition["classification"] == "TRANSITION / UNCERTAIN"
    assert "no trend or range classification is forced" in transition["reason"].lower()
    assert classify_adx(None)["classification"] == "UNAVAILABLE"


def test_bollinger_and_zscore_are_consistent() -> None:
    close = pd.Series(np.linspace(10, 20, 40))
    bands = bollinger_bands(close, 20, 2.0)
    z = z_score(close, 20)
    middle = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    assert bands["upper"].iloc[-1] == pytest.approx(middle.iloc[-1] + 2 * std.iloc[-1])
    assert bands["lower"].iloc[-1] == pytest.approx(middle.iloc[-1] - 2 * std.iloc[-1])
    assert z.iloc[-1] == pytest.approx((close.iloc[-1] - middle.iloc[-1]) / std.iloc[-1])


def test_obv_accumulates_signed_volume() -> None:
    close = pd.Series([10, 11, 12, 11, 10])
    volume = pd.Series([100, 100, 100, 100, 100])
    obv = on_balance_volume(close, volume)
    assert obv.iloc[-1] == pytest.approx(0.0)  # +100 +100 -100 -100


# ---------------------------------------------------------------------------
# Turtle System 1 / System 2
# ---------------------------------------------------------------------------
def test_turtle_keeps_system_1_and_system_2_separate_and_excludes_forming_candle() -> None:
    now = datetime.now(UTC)
    frame = make_frame(260, freq="D", start=100.0, step=0.8, wobble=0.5, end=now - timedelta(minutes=1))
    recent_20_high = float(frame["high"].iloc[-22:-2].max())
    last_completed_close = float(frame["close"].iloc[-2])
    frame.loc[len(frame) - 30, "high"] = (recent_20_high + last_completed_close) / 2.0
    # Above the 20-bar high but below the current close: only the 55-bar window sees it.
    result = turtle_system(frame, timeframe="1D", market_open=True, now=now)
    assert result["forming_candle_excluded"] is not None
    completed = frame.iloc[:-1]
    expected_20 = float(completed["high"].iloc[-21:-1].max())
    expected_55 = float(completed["high"].iloc[-56:-1].max())
    assert result["system_1"]["long_breakout_level"] == pytest.approx(round(expected_20, 2))
    assert result["system_2"]["long_breakout_level"] == pytest.approx(round(expected_55, 2))
    assert result["system_1"]["long_breakout_level"] != result["system_2"]["long_breakout_level"]
    assert result["system_1"]["long_breakout"] is True
    assert result["system_2"]["long_breakout"] is True
    assert result["long_signal"] is True


def test_turtle_short_requires_downtrend_filter() -> None:
    now = datetime.now(UTC)
    frame = make_frame(260, freq="D", start=300.0, step=-0.8, wobble=0.5, end=now - timedelta(minutes=1))
    result = turtle_system(frame, timeframe="1D", market_open=False, now=now)
    assert result["system_1"]["short_breakout"] is True
    assert result["trend_filter"]["direction"] == "down"
    assert result["short_signal"] is True


# ---------------------------------------------------------------------------
# Mean reversion and momentum
# ---------------------------------------------------------------------------
def test_mean_reversion_never_activates_in_trending_regime() -> None:
    frame = make_frame(120, freq="D")
    result = mean_reversion_signal(frame, regime=TRENDING, timeframe="1D")
    assert result["status"] == "inactive"
    assert result["long"] is False and result["short"] is False
    assert "requires RANGING" in result["reasons"][0]


def test_mean_reversion_reports_unsatisfiable_strict_pair() -> None:
    frame = make_frame(120, freq="D")
    result = mean_reversion_signal(frame, regime=RANGING, timeframe="1D")
    assert "structural_conflict" in result
    assert result["long"] is False
    assert any("mutually exclusive" in reason for reason in result["reasons"])


def test_momentum_is_unverifiable_for_an_index() -> None:
    frame = make_frame(80, freq="D")
    result = momentum_breakout_signal(frame, instrument_type="index", timeframe="1D")
    assert result["status"] == "unverifiable"
    assert result["long"] is False and result["short"] is False
    assert result["volume_reliability"]["reliable"] is False


def test_momentum_long_needs_breakout_volume_and_obv() -> None:
    frame = make_frame(80, freq="D", step=0.5, wobble=0.3)
    frame.loc[len(frame) - 1, "volume"] = 1_000_000.0
    result = momentum_breakout_signal(frame, instrument_type="stock", timeframe="1D")
    assert result["status"] == "active"
    assert result["long"] is True
    assert result["conditions"]["long"]["volume_above_1_5x"] is True
    assert result["conditions"]["long"]["obv_rising"] is True


# ---------------------------------------------------------------------------
# Data quality
# ---------------------------------------------------------------------------
def test_null_provider_row_is_incomplete_and_never_live() -> None:
    dates = pd.bdate_range("2026-11-02", "2026-12-16", tz="UTC") + pd.Timedelta(hours=3, minutes=45)
    frame = pd.DataFrame(
        {
            "timestamp": dates,
            "open": np.arange(len(dates), dtype=float) + 100,
            "high": np.arange(len(dates), dtype=float) + 101,
            "low": np.arange(len(dates), dtype=float) + 99,
            "close": np.arange(len(dates), dtype=float) + 100.5,
            "volume": 1000.0,
        }
    )
    missing_day = pd.Timestamp("2026-12-15 03:45", tz="UTC")
    frame.loc[frame["timestamp"] == missing_day, ["open", "high", "low", "close", "volume"]] = np.nan
    report = assess_candles(
        frame,
        timeframe="1D",
        now=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
        market_open=False,
        provider="yahoo_chart",
        instrument="^NSEI",
    )
    assert report["status"] == INCOMPLETE
    assert report["null_ohlc_rows"] == 1
    assert "2026-12-15" in report["possible_missing_sessions"]
    assert report["status"] != LIVE


def test_fresh_intraday_is_live_and_old_data_is_stale() -> None:
    now = datetime(2026, 12, 16, 6, 0, tzinfo=UTC)  # 11:30 IST
    frame = make_frame(60, freq="5min", end=now - timedelta(minutes=1))
    fresh = assess_candles(frame, timeframe="5M", now=now, market_open=True, provider="upstox")
    assert fresh["status"] == LIVE, fresh
    stale = assess_candles(
        frame, timeframe="5M", now=now + timedelta(hours=2), market_open=True, provider="upstox"
    )
    assert stale["status"] == STALE
    assert stale["status"] != LIVE


# ---------------------------------------------------------------------------
# Position sizing and contracts
# ---------------------------------------------------------------------------
def test_linear_position_sizing_and_lot_rounding() -> None:
    base = size_position(
        equity=100_000, risk_pct=1, entry=100, stop=95, direction="long",
        spec=ContractSpec(point_value=1, lot_size=1, tick_size=0.05, slippage_ticks=0),
    )
    assert base["available"] is True
    assert base["quantity"] == 200
    assert base["estimated_max_loss"] == pytest.approx(1000.0)

    futures = size_position(
        equity=100_000, risk_pct=1, entry=20_000, stop=19_900, direction="long",
        spec=ContractSpec(point_value=50, lot_size=1, tick_size=0.05, slippage_ticks=0),
    )
    assert futures["quantity"] == 0 or futures["available"] is False

    lots = size_position(
        equity=1_000_000, risk_pct=1, entry=100, stop=95, direction="long",
        spec=ContractSpec(point_value=1, lot_size=25, tick_size=0.05, slippage_ticks=0),
    )
    assert lots["available"] is True
    assert lots["quantity"] % 25 == 0


def test_position_sizing_rejects_invalid_stop() -> None:
    result = size_position(equity=100_000, risk_pct=1, entry=100, stop=105, direction="long")
    assert result["available"] is False
    assert any("long stop" in reason for reason in result["reasons"])


def test_option_sizing_requires_actual_contract_specs() -> None:
    missing = size_option_position(
        equity=1_000_000, risk_pct=1, option_premium=None, option_stop_premium=None, lot_size=None
    )
    assert missing["available"] is False
    assert "POSITION SIZE UNAVAILABLE" in missing["reasons"][0]

    sized = size_option_position(
        equity=1_000_000,
        risk_pct=1,
        option_premium=100,
        option_stop_premium=80,
        lot_size=50,
        expiry="2026-12-24",
    )
    assert sized["available"] is True
    assert sized["quantity"] == 500
    assert sized["estimated_max_loss"] == pytest.approx(10_000.0)


# ---------------------------------------------------------------------------
# Stops, reward-to-risk, portfolio risk, risk parity
# ---------------------------------------------------------------------------
def test_stop_plan_uses_atr_multiple_and_never_widens() -> None:
    plan = stop_and_exit_plan(entry=100, atr_value=10, direction="long", engine="turtle")
    assert plan["initial_stop"] == 80
    tightened = stop_and_exit_plan(
        entry=100, atr_value=10, direction="long", engine="turtle", current_stop=90
    )
    assert tightened["effective_stop"] == 90
    widened = stop_and_exit_plan(
        entry=100, atr_value=10, direction="long", engine="turtle", current_stop=70
    )
    assert widened["stop_widened"] is True
    assert widened["effective_stop"] == 80


def test_reward_to_risk_is_not_rounded_into_validity() -> None:
    accepted = reward_to_risk(entry=100, stop=95, target=110, direction="long")
    assert accepted["accepted"] is True
    assert accepted["reward_to_risk"] == pytest.approx(2.0)
    rejected = reward_to_risk(entry=100, stop=95, target=109.9, direction="long")
    assert rejected["accepted"] is False
    invalid = reward_to_risk(entry=100, stop=105, target=110, direction="long")
    assert invalid["available"] is False


def test_open_portfolio_risk_enforces_two_percent_cap() -> None:
    rejected = open_portfolio_risk(
        equity=100_000,
        open_positions=[{"max_loss": 1500}],
        proposed_max_loss=600,
        max_concurrent_risk_pct=2.0,
    )
    assert rejected["accepted"] is False
    assert rejected["remaining_capacity"] == pytest.approx(500.0)
    accepted = open_portfolio_risk(
        equity=100_000,
        open_positions=[{"max_loss": 1500}],
        proposed_max_loss=400,
        max_concurrent_risk_pct=2.0,
    )
    assert accepted["accepted"] is True


def test_risk_parity_rejects_single_asset_and_balances_four_assets() -> None:
    single = pd.DataFrame({"A": np.random.default_rng(1).normal(0, 0.01, 200)})
    report = risk_parity(single)
    assert report["available"] is False
    assert any("single-asset" in reason for reason in report["reasons"])

    rng = np.random.default_rng(7)
    base = rng.normal(0, 0.01, (300, 4))
    returns = pd.DataFrame(base * np.array([0.5, 1.0, 1.5, 2.0]), columns=list("ABCD"))
    balanced = risk_parity(returns)
    assert balanced["available"] is True
    contributions = balanced["equal_risk_contribution"]["component_contributions"]
    assert sum(contributions.values()) == pytest.approx(100.0, abs=0.5)
    assert balanced["equal_risk_contribution"]["max_contribution_pct"] <= 25.5
    assert balanced["inverse_volatility"]["meets_25pct_cap"] is False
    assert balanced["equal_risk_contribution"]["meets_25pct_cap"] is True


# ---------------------------------------------------------------------------
# Two-of-three confirmation and full decision
# ---------------------------------------------------------------------------
def test_two_of_three_and_unverifiable_never_counts() -> None:
    turtle = {"long_signal": True, "short_signal": False, "reasons": []}
    mean = {"status": "inactive", "long": False, "short": False, "reasons": ["trending"]}
    momentum = {"status": "active", "long": True, "short": False, "reasons": []}
    confirmed = confirm_two_of_three(turtle=turtle, mean_reversion=mean, momentum=momentum)
    assert confirmed["decision"] == BUY_CANDIDATE
    assert confirmed["long_vote_count"] == 2

    unverifiable = confirm_two_of_three(
        turtle=turtle,
        mean_reversion=mean,
        momentum={"status": "unverifiable", "long": False, "short": False, "reasons": ["index volume"]},
    )
    assert unverifiable["decision"] == NO_TRADE
    assert "momentum_breakout" in unverifiable["unverifiable"]
    assert unverifiable["long_vote_count"] == 1


def test_full_decision_fails_closed_on_stale_data() -> None:
    turtle = {"long_signal": True, "short_signal": False, "system_1": {"close": 100.0}, "reasons": []}
    mean = {"status": "inactive", "long": False, "short": False, "reasons": []}
    momentum = {"status": "active", "long": True, "short": False, "reasons": []}
    regime = market_regime(make_frame(120, freq="D"), timeframe="1D")
    decision = evaluate_signal(
        ticker="TEST",
        timeframe="1D",
        turtle=turtle,
        mean_reversion=mean,
        momentum=momentum,
        regime=regime,
        data_status=STALE,
        atr_value=5.0,
        equity=100_000,
    )
    assert decision["decision"] == DATA_UNAVAILABLE


def test_full_decision_sizes_and_accepts_two_votes() -> None:
    turtle = {"long_signal": True, "short_signal": False, "system_1": {"close": 100.0}, "reasons": []}
    mean = {"status": "inactive", "long": False, "short": False, "reasons": []}
    momentum = {"status": "active", "long": True, "short": False, "reasons": []}
    regime = market_regime(make_frame(120, freq="D"), timeframe="1D")
    decision = evaluate_signal(
        ticker="TEST",
        timeframe="1D",
        turtle=turtle,
        mean_reversion=mean,
        momentum=momentum,
        regime=regime,
        data_status="DELAYED",
        atr_value=5.0,
        equity=100_000,
        risk_pct=1.0,
    )
    assert decision["decision"] == BUY_CANDIDATE, decision
    assert decision["position_sizing"]["available"] is True
    assert decision["position_sizing"]["quantity"] == 100
    assert decision["reward_to_risk"]["reward_to_risk"] == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# Backtest: no look-ahead
# ---------------------------------------------------------------------------
def test_backtest_fills_next_open_and_reports_metrics() -> None:
    frame = make_frame(500, freq="D", start=100.0, step=0.3, wobble=0.2)
    frame["volume"] = 1000.0 * (1.06 ** np.arange(len(frame)))
    report = run_engine_backtest(
        frame,
        config=EngineBacktestConfig(warmup=210),
        volume_reliable=True,
    )
    assert report["available"] is True
    for trade in report["trades"]:
        assert trade["entry_index"] == trade["signal_index"] + 1
    metrics = report["metrics"]
    for key in ("win_rate", "expectancy_r", "profit_factor", "max_drawdown_pct", "sharpe_daily_annualized"):
        assert key in metrics


def test_backtest_without_reliable_volume_has_no_momentum_votes() -> None:
    frame = make_frame(500, freq="D", start=100.0, step=0.3, wobble=0.2)
    report = run_engine_backtest(frame, volume_reliable=False)
    assert report["available"] is True
    # Turtle alone (mean reversion inactive on this trend) cannot reach 2 of 3.
    assert report["metrics"]["trades"] == 0
