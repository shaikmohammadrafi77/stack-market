"""Backtester tests: no look-ahead, costs, metrics and honest unavailability."""

from __future__ import annotations

import pandas as pd
import pytest

from app.services.analysis.backtest import (
    BacktestConfig,
    chronological_split,
    run_backtest,
    walk_forward,
)
from tests.analysis_fixtures import make_frame


def _trend_frame(rows: int = 420, step: float = 0.5) -> pd.DataFrame:
    return make_frame(rows, freq="D", start=100.0, step=step, wobble=0.2)


def _breakout_last_bar(frame: pd.DataFrame) -> pd.DataFrame:
    prior_high = float(frame["high"].iloc[-21:-1].max())
    last = frame.index[-1]
    frame.loc[last, "close"] = prior_high + 2.0
    frame.loc[last, "high"] = prior_high + 2.2
    frame.loc[last, "open"] = prior_high + 0.1
    frame.loc[last, "low"] = prior_high
    frame.loc[last, "volume"] = 50_000.0
    return frame


def test_signal_on_last_bar_is_not_filled_without_a_next_bar() -> None:
    frame = _breakout_last_bar(make_frame(320, freq="D", step=0.01, wobble=0.15))
    result = run_backtest(frame)
    assert result["available"] is True
    assert result["trades"] == []


def test_entry_fills_on_the_bar_after_the_signal() -> None:
    base = _breakout_last_bar(make_frame(320, freq="D", step=0.01, wobble=0.15))
    signal_bar = base.iloc[-1]
    next_timestamp = pd.Timestamp(signal_bar["timestamp"]) + pd.Timedelta(days=1)
    extra = pd.DataFrame(
        [
            {
                "timestamp": next_timestamp,
                "open": float(signal_bar["close"]),
                "high": float(signal_bar["close"]) + 0.2,
                "low": float(signal_bar["close"]) - 0.2,
                "close": float(signal_bar["close"]) + 0.1,
                "volume": 12_000.0,
            }
        ]
    )
    extended = pd.concat([base, extra], ignore_index=True)
    result = run_backtest(extended)
    assert len(result["trades"]) == 1
    trade = result["trades"][0]
    assert trade["entry_time"] == next_timestamp.isoformat()
    assert trade["exit_reason"] == "end_of_data"


def test_costs_reduce_returns() -> None:
    frame = _trend_frame()
    cheap = run_backtest(
        frame, config=BacktestConfig(cost_bps_per_side=0.0, slippage_bps=0.0)
    )
    expensive = run_backtest(
        frame, config=BacktestConfig(cost_bps_per_side=50.0, slippage_bps=25.0)
    )
    assert cheap["metrics"]["trades"] >= 1
    assert (
        expensive["metrics"]["total_return_pct"]
        < cheap["metrics"]["total_return_pct"]
    )


def test_metrics_include_full_risk_report() -> None:
    result = run_backtest(_trend_frame())
    metrics = result["metrics"]
    for key in (
        "win_rate",
        "profit_factor",
        "max_drawdown_pct",
        "expectancy",
        "sharpe",
        "sortino",
        "total_return_pct",
        "trades",
        "benchmark_return_pct",
        "excess_return_pct",
    ):
        assert key in metrics
    assert 0.0 <= metrics["win_rate"] <= 100.0
    assert metrics["max_drawdown_pct"] >= 0.0
    assert result["benchmark"]["label"] == "buy_and_hold"
    assert result["costs"]["cost_bps_per_side"] == 10.0
    assert result["period"]["bars"] == 420


def test_stop_and_target_are_on_the_correct_side() -> None:
    result = run_backtest(_trend_frame())
    for trade in result["trades"]:
        assert trade["stop"] < trade["entry_price"] < trade["target"]


def test_insufficient_history_is_reported() -> None:
    result = run_backtest(make_frame(30, freq="D"))
    assert result["available"] is False
    assert "at least" in result["reason"].lower()


def test_chronological_split_produces_three_windows() -> None:
    result = chronological_split(_trend_frame(500))
    assert result["available"] is True
    assert set(result["windows"]) == {"train", "validation", "out_of_sample"}
    assert result["headline"] == "out_of_sample"
    assert "note" in result


def test_walk_forward_reports_folds_and_aggregate() -> None:
    result = walk_forward(_trend_frame(600), folds=3)
    assert result["available"] is True
    assert result["folds"]
    assert result["aggregate_out_of_sample"]["folds_evaluated"] == len(result["folds"])
    for fold in result["folds"]:
        assert "selected_params" in fold
        assert "test_metrics" in fold


def test_walk_forward_insufficient_history() -> None:
    result = walk_forward(make_frame(120, freq="D"))
    assert result["available"] is False


def test_config_defaults_are_documented_values() -> None:
    config = BacktestConfig()
    assert config.cost_bps_per_side == 10.0
    assert config.slippage_bps == 5.0
    assert config.risk_per_trade_pct == 1.0
    assert config.stop_atr == 2.0
    assert config.target_atr == 3.0
    assert pytest.approx(config.target_atr / config.stop_atr) == 1.5
