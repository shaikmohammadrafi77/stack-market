"""Event-driven backtester with costs, chronological splits and walk-forward.

The baseline strategy is intentionally simple and fully documented in
``docs/STRATEGY_RULES.md``. Signals are evaluated on a completed bar and filled
at the *next* open, so there is no look-ahead. Every result reports the exact
period, costs and data source it used; no result is extrapolated beyond that.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr, slope, sma
from app.services.analysis.timeframes import validate_ohlcv


@dataclass(frozen=True)
class BacktestConfig:
    lookback: int = 20
    atr_period: int = 14
    stop_atr: float = 2.0
    target_atr: float = 3.0
    cost_bps_per_side: float = 10.0
    slippage_bps: float = 5.0
    risk_per_trade_pct: float = 1.0
    min_bars_held: int = 3
    initial_capital: float = 1_000_000.0


def _round(value: float | None, digits: int = 4) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), digits)


def _prepare(df: pd.DataFrame, config: BacktestConfig) -> pd.DataFrame:
    frame = validate_ohlcv(df).reset_index(drop=True).copy()
    close = frame["close"]
    frame["sma50"] = sma(close, 50)
    frame["sma200"] = sma(close, 200)
    frame["sma50_slope"] = slope(frame["sma50"], 5)
    frame["atr"] = atr(frame, config.atr_period)
    frame["prior_high"] = frame["high"].rolling(config.lookback).max().shift(1)
    return frame


def _entry_signal(row: pd.Series) -> bool:
    if pd.isna(row["prior_high"]) or pd.isna(row["atr"]) or pd.isna(row["sma200"]):
        return False
    if pd.isna(row["sma50_slope"]):
        return False
    return bool(
        row["close"] > row["prior_high"]
        and row["close"] > row["sma200"]
        and row["sma50_slope"] > 0
        and row["atr"] > 0
    )


def run_backtest(
    df: pd.DataFrame,
    *,
    config: BacktestConfig | None = None,
    label: str = "full",
) -> dict[str, Any]:
    """Run the long-only trend baseline over one OHLCV frame."""
    config = config or BacktestConfig()
    frame = _prepare(df, config)
    if len(frame) < 60:
        return {
            "label": label,
            "available": False,
            "reason": f"Need at least 60 bars for this backtest; got {len(frame)}.",
            "config": asdict(config),
        }

    equity = float(config.initial_capital)
    cash = equity
    position: dict[str, Any] | None = None
    trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    pending_entry = False
    skip_next_signal = False

    cost_rate = (config.cost_bps_per_side + config.slippage_bps) / 10_000.0

    for index in range(len(frame)):
        row = frame.iloc[index]
        timestamp = pd.Timestamp(row["timestamp"])

        # --- manage an open position with this bar's OHLC -----------------
        if position is not None:
            exit_price = None
            reason = None
            open_price = float(row["open"])
            if float(row["low"]) <= position["stop"]:
                # Conservative gap handling: fill at the open if it gapped through.
                exit_price = min(open_price, position["stop"])
                reason = "stop_loss"
            elif float(row["high"]) >= position["target"]:
                exit_price = max(open_price, position["target"])
                reason = "target"
            elif (
                index - position["entry_index"] >= config.min_bars_held
                and not pd.isna(row["sma50"])
                and float(row["close"]) < float(row["sma50"])
            ):
                exit_price = float(row["close"])
                reason = "trend_break"

            if exit_price is not None:
                exit_fill = exit_price * (1.0 - cost_rate)
                quantity = position["quantity"]
                proceeds = exit_fill * quantity
                pnl = proceeds - position["cost"]
                cash += proceeds
                trades.append(
                    {
                        "entry_time": position["entry_time"],
                        "exit_time": timestamp.isoformat(),
                        "entry_price": _round(position["entry_price"], 4),
                        "exit_price": _round(exit_fill, 4),
                        "quantity": quantity,
                        "stop": _round(position["stop"], 4),
                        "target": _round(position["target"], 4),
                        "pnl": _round(pnl, 2),
                        "pnl_pct": _round(
                            (exit_fill / position["entry_price"] - 1.0) * 100.0, 4
                        ),
                        "bars_held": int(index - position["entry_index"]),
                        "exit_reason": reason,
                    }
                )
                position = None
                skip_next_signal = True

        # --- scheduled entry at this bar's open ---------------------------
        if pending_entry and position is None:
            pending_entry = False
            open_price = float(row["open"])
            entry_fill = open_price * (1.0 + cost_rate)
            atr_value = float(frame.iloc[index - 1]["atr"])
            stop = entry_fill - config.stop_atr * atr_value
            target = entry_fill + config.target_atr * atr_value
            risk_per_share = entry_fill - stop
            risk_amount = equity * config.risk_per_trade_pct / 100.0
            quantity = (
                int(math.floor(risk_amount / risk_per_share)) if risk_per_share > 0 else 0
            )
            quantity = min(quantity, int(math.floor(cash / entry_fill))) if entry_fill > 0 else 0
            if quantity >= 1:
                cost = entry_fill * quantity
                cash -= cost
                position = {
                    "entry_time": timestamp.isoformat(),
                    "entry_index": index,
                    "entry_price": entry_fill,
                    "quantity": quantity,
                    "stop": stop,
                    "target": target,
                    "cost": cost,
                }

        # --- signal on the completed bar (fill happens next bar) ----------
        if position is None and not pending_entry and not skip_next_signal:
            if _entry_signal(row):
                pending_entry = True
        skip_next_signal = False

        # --- mark to market ----------------------------------------------
        holdings = 0.0
        if position is not None and index + 1 < len(frame):
            holdings = float(row["close"]) * position["quantity"]
        current_equity = cash + holdings
        equity = current_equity
        equity_curve.append(
            {
                "timestamp": timestamp.isoformat(),
                "equity": round(current_equity, 2),
                "in_position": position is not None,
            }
        )

    # Close any remaining position at the final close (marked, not timed out).
    if position is not None:
        final_close = float(frame["close"].iloc[-1])
        exit_fill = final_close * (1.0 - cost_rate)
        proceeds = exit_fill * position["quantity"]
        pnl = proceeds - position["cost"]
        cash += proceeds
        trades.append(
            {
                "entry_time": position["entry_time"],
                "exit_time": pd.Timestamp(frame["timestamp"].iloc[-1]).isoformat(),
                "entry_price": _round(position["entry_price"], 4),
                "exit_price": _round(exit_fill, 4),
                "quantity": position["quantity"],
                "stop": _round(position["stop"], 4),
                "target": _round(position["target"], 4),
                "pnl": _round(pnl, 2),
                "pnl_pct": _round((exit_fill / position["entry_price"] - 1.0) * 100.0, 4),
                "bars_held": int(len(frame) - 1 - position["entry_index"]),
                "exit_reason": "end_of_data",
            }
        )
        position = None
        if equity_curve:
            equity_curve[-1]["equity"] = round(cash, 2)
            equity_curve[-1]["in_position"] = False
    final_equity = float(cash)

    metrics = _metrics(
        trades,
        equity_curve,
        initial_capital=config.initial_capital,
        final_equity=final_equity,
    )
    benchmark = _buy_and_hold(frame, config.initial_capital)
    metrics["benchmark_return_pct"] = benchmark["return_pct"]
    metrics["excess_return_pct"] = (
        None
        if metrics["total_return_pct"] is None or benchmark["return_pct"] is None
        else round(metrics["total_return_pct"] - benchmark["return_pct"], 4)
    )

    return {
        "label": label,
        "available": True,
        "config": asdict(config),
        "period": {
            "start": pd.Timestamp(frame["timestamp"].iloc[0]).isoformat(),
            "end": pd.Timestamp(frame["timestamp"].iloc[-1]).isoformat(),
            "bars": int(len(frame)),
        },
        "metrics": metrics,
        "trades": trades,
        "equity_curve": equity_curve,
        "benchmark": benchmark,
        "costs": {
            "cost_bps_per_side": config.cost_bps_per_side,
            "slippage_bps": config.slippage_bps,
            "applied_to": "entry and exit fills",
        },
        "no_lookahead": "Signal on close of bar t; fill at open of bar t+1.",
        "source": df.attrs.get("source"),
        "note": (
            "Simulated results for this exact period and cost model only. "
            "Past performance does not guarantee future results."
        ),
    }


def _metrics(
    trades: list[dict[str, Any]],
    equity_curve: list[dict[str, Any]],
    *,
    initial_capital: float,
    final_equity: float,
) -> dict[str, Any]:
    pnls = [float(trade["pnl"]) for trade in trades]
    returns = [float(trade["pnl_pct"]) / 100.0 for trade in trades]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))

    equities = [float(point["equity"]) for point in equity_curve] or [initial_capital]
    peak = equities[0]
    max_dd = 0.0
    for value in equities:
        peak = max(peak, value)
        if peak > 0:
            max_dd = max(max_dd, (peak - value) / peak * 100.0)

    daily_returns: list[float] = []
    for previous, current in zip(equities, equities[1:], strict=False):
        if previous > 0:
            daily_returns.append(current / previous - 1.0)

    mean_return = float(np.mean(daily_returns)) if daily_returns else 0.0
    std_return = (
        float(np.std(daily_returns, ddof=1)) if len(daily_returns) > 1 else 0.0
    )
    downside = [value for value in daily_returns if value < 0]
    downside_std = float(np.sqrt(np.mean(np.square(downside)))) if downside else 0.0

    total_return_pct = (
        (final_equity / initial_capital - 1.0) * 100.0 if initial_capital > 0 else None
    )

    return {
        "initial_capital": round(initial_capital, 2),
        "final_equity": round(final_equity, 2),
        "total_return_pct": _round(total_return_pct),
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": _round(len(wins) / len(pnls) * 100.0) if pnls else None,
        "profit_factor": _round(gross_profit / gross_loss) if gross_loss > 0 else None,
        "avg_win": _round(sum(wins) / len(wins)) if wins else None,
        "avg_loss": _round(sum(losses) / len(losses)) if losses else None,
        "expectancy": _round(sum(pnls) / len(pnls)) if pnls else None,
        "avg_trade_return_pct": _round(float(np.mean(returns)) * 100.0) if returns else None,
        "max_drawdown_pct": _round(max_dd),
        "sharpe": _round(mean_return / std_return * math.sqrt(252)) if std_return > 0 else None,
        "sortino": _round(mean_return / downside_std * math.sqrt(252))
        if downside_std > 0
        else None,
        "exposure_pct": _round(
            sum(1 for point in equity_curve if point["in_position"])
            / max(1, len(equity_curve))
            * 100.0
        ),
    }


def _buy_and_hold(frame: pd.DataFrame, capital: float) -> dict[str, Any]:
    first_close = float(frame["close"].iloc[0])
    last_close = float(frame["close"].iloc[-1])
    if first_close <= 0:
        return {"return_pct": None}
    quantity = int(math.floor(capital / first_close))
    return {
        "label": "buy_and_hold",
        "return_pct": _round((last_close / first_close - 1.0) * 100.0),
        "final_equity": round(quantity * last_close, 2),
        "note": "Benchmark uses no costs, no stop and no position sizing.",
    }


def chronological_split(
    df: pd.DataFrame, *, config: BacktestConfig | None = None
) -> dict[str, Any]:
    """Run the same fixed rules on 60% train / 20% validation / 20% test windows."""
    frame = validate_ohlcv(df)
    total = len(frame)
    if total < 150:
        return {
            "available": False,
            "reason": f"Need at least 150 bars for a chronological split; got {total}.",
        }
    train_end = int(total * 0.6)
    validation_end = int(total * 0.8)
    windows = {
        "train": frame.iloc[:train_end],
        "validation": frame.iloc[train_end:validation_end],
        "out_of_sample": frame.iloc[validation_end:],
    }
    results = {
        name: run_backtest(part, config=config, label=name) for name, part in windows.items()
    }
    oos = results["out_of_sample"].get("metrics") or {}
    return {
        "available": True,
        "windows": results,
        "headline": "out_of_sample",
        "headline_metrics": oos,
        "note": (
            "Parameters are fixed defaults, not fitted on the train window, so the "
            "out-of-sample window is a genuine chronological hold-out."
        ),
    }


WALK_FORWARD_GRID: tuple[dict[str, float | int], ...] = (
    {"lookback": 20, "stop_atr": 1.5, "target_atr": 3.0},
    {"lookback": 20, "stop_atr": 2.0, "target_atr": 3.0},
    {"lookback": 50, "stop_atr": 2.0, "target_atr": 3.0},
    {"lookback": 50, "stop_atr": 2.0, "target_atr": 4.0},
)


def walk_forward(
    df: pd.DataFrame,
    *,
    folds: int = 4,
    config: BacktestConfig | None = None,
) -> dict[str, Any]:
    """Select parameters on each train window, report the next-window result."""
    frame = validate_ohlcv(df)
    total = len(frame)
    if total < 300:
        return {
            "available": False,
            "reason": f"Need at least 300 bars for walk-forward; got {total}.",
        }
    base = config or BacktestConfig()
    fold_size = total // (folds + 1)
    if fold_size < 60:
        return {
            "available": False,
            "reason": "Not enough bars per walk-forward fold.",
        }

    fold_results: list[dict[str, Any]] = []
    for fold in range(folds):
        train_start = fold * fold_size
        test_start = train_start + fold_size
        test_end = min(test_start + fold_size, total)
        train = frame.iloc[train_start:test_start]
        test = frame.iloc[test_start:test_end]
        if len(train) < 60 or len(test) < 30:
            continue

        best: dict[str, Any] | None = None
        for params in WALK_FORWARD_GRID:
            candidate = BacktestConfig(**{**asdict(base), **params})
            result = run_backtest(train, config=candidate, label="train")
            if not result.get("available"):
                continue
            metrics = result["metrics"]
            score = (
                metrics.get("profit_factor") or 0.0,
                metrics.get("expectancy") or 0.0,
            )
            if best is None or score > best["score"]:
                best = {"score": score, "params": params, "metrics": metrics}
        if best is None:
            continue

        chosen = BacktestConfig(**{**asdict(base), **best["params"]})
        test_result = run_backtest(test, config=chosen, label="test")
        fold_results.append(
            {
                "fold": fold + 1,
                "train_period": {
                    "start": pd.Timestamp(train["timestamp"].iloc[0]).isoformat(),
                    "end": pd.Timestamp(train["timestamp"].iloc[-1]).isoformat(),
                },
                "test_period": {
                    "start": pd.Timestamp(test["timestamp"].iloc[0]).isoformat(),
                    "end": pd.Timestamp(test["timestamp"].iloc[-1]).isoformat(),
                },
                "selected_params": best["params"],
                "train_metrics": best["metrics"],
                "test_metrics": test_result.get("metrics"),
                "test_available": bool(test_result.get("available")),
            }
        )

    if not fold_results:
        return {"available": False, "reason": "No walk-forward fold could be evaluated."}

    test_returns = [
        fold["test_metrics"]["total_return_pct"]
        for fold in fold_results
        if fold.get("test_metrics") and fold["test_metrics"].get("total_return_pct") is not None
    ]
    test_pfs = [
        fold["test_metrics"]["profit_factor"]
        for fold in fold_results
        if fold.get("test_metrics") and fold["test_metrics"].get("profit_factor") is not None
    ]
    return {
        "available": True,
        "folds": fold_results,
        "aggregate_out_of_sample": {
            "folds_evaluated": len(fold_results),
            "mean_test_return_pct": _round(float(np.mean(test_returns))) if test_returns else None,
            "mean_test_profit_factor": _round(float(np.mean(test_pfs))) if test_pfs else None,
            "positive_folds": sum(1 for value in test_returns if value > 0),
        },
        "note": (
            "Each fold selects parameters on the train window and is evaluated on the "
            "next, untouched window. Folds are small; results are descriptive."
        ),
    }


def serializable_timestamp(value: Any) -> str:
    if isinstance(value, (pd.Timestamp, datetime)):
        return pd.Timestamp(value).isoformat()
    return str(value)
