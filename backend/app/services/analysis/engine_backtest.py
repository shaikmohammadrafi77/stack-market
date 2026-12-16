"""No-look-ahead event-driven backtest for the three validated engines.

Signals are evaluated on completed bars and filled at the *next* open. Stops,
targets and exits are evaluated only on later bars. Costs, slippage, position
sizing and per-engine / per-regime attribution are recorded. Results are
historical descriptions, never a promise of future accuracy.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr, directional_movement, ema, rsi, volume_sma
from app.services.analysis.trading_system import (
    bollinger_bands,
    classify_adx,
    on_balance_volume,
    z_score,
)
from app.services.analysis.timeframes import validate_ohlcv


@dataclass(frozen=True)
class EngineBacktestConfig:
    initial_capital: float = 1_000_000.0
    risk_per_trade_pct: float = 1.0
    cost_bps_per_side: float = 10.0
    slippage_bps: float = 5.0
    atr_period: int = 20
    ema_period: int = 200
    turtle_short: int = 20
    turtle_long: int = 55
    swing_lookback: int = 10
    stop_atr_trend: float = 2.0
    stop_atr_mean_reversion: float = 1.5
    target_r_multiple: float = 2.0
    time_stop_bars: int = 5
    max_bars_in_trade: int = 60
    warmup: int = 210


def _safe(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _prepare(df: pd.DataFrame, config: EngineBacktestConfig) -> pd.DataFrame:
    frame = validate_ohlcv(df).reset_index(drop=True).copy()
    close = frame["close"]
    frame["atr"] = atr(frame, config.atr_period)
    frame["ema200"] = ema(close, config.ema_period)
    frame["ema200_slope"] = (
        (frame["ema200"] - frame["ema200"].shift(20)) / frame["ema200"].shift(20) * 100.0
    )
    movement = directional_movement(frame, 14)
    frame["adx"] = movement["adx"]
    frame["rsi2"] = rsi(close, 2)
    bands = bollinger_bands(close, 20, 2.0)
    frame["bb_upper"] = bands["upper"]
    frame["bb_middle"] = bands["middle"]
    frame["bb_lower"] = bands["lower"]
    frame["zscore"] = z_score(close, 20)
    frame["volume_avg20"] = volume_sma(frame["volume"], 20)
    frame["obv"] = on_balance_volume(close, frame["volume"])
    frame["obv_rising"] = frame["obv"] > frame["obv"].shift(5)
    frame["obv_falling"] = frame["obv"] < frame["obv"].shift(5)
    frame["prior_high_20"] = frame["high"].rolling(config.turtle_short).max().shift(1)
    frame["prior_low_20"] = frame["low"].rolling(config.turtle_short).min().shift(1)
    frame["prior_high_55"] = frame["high"].rolling(config.turtle_long).max().shift(1)
    frame["prior_low_55"] = frame["low"].rolling(config.turtle_long).min().shift(1)
    frame["swing_high"] = frame["high"].rolling(config.swing_lookback).max().shift(1)
    frame["swing_low"] = frame["low"].rolling(config.swing_lookback).min().shift(1)
    frame["turtle_exit_low_10"] = frame["low"].rolling(10).min()
    frame["turtle_exit_high_10"] = frame["high"].rolling(10).max()
    frame["turtle_exit_low_20"] = frame["low"].rolling(20).min()
    frame["turtle_exit_high_20"] = frame["high"].rolling(20).max()
    return frame


def _bar_votes(row: pd.Series, *, volume_reliable: bool) -> dict[str, str]:
    regime = classify_adx(_safe(row["adx"]))["classification"]
    slope = _safe(row["ema200_slope"])
    close = float(row["close"])
    votes: dict[str, str] = {}

    turtle_long = bool(
        slope is not None
        and slope > 0
        and (
            (_safe(row["prior_high_20"]) is not None and close > float(row["prior_high_20"]))
            or (_safe(row["prior_high_55"]) is not None and close > float(row["prior_high_55"]))
        )
    )
    turtle_short = bool(
        slope is not None
        and slope < 0
        and (
            (_safe(row["prior_low_20"]) is not None and close < float(row["prior_low_20"]))
            or (_safe(row["prior_low_55"]) is not None and close < float(row["prior_low_55"]))
        )
    )
    votes["turtle_trend"] = "long" if turtle_long else "short" if turtle_short else "inactive"

    if regime != "RANGING" or _safe(row["rsi2"]) is None or _safe(row["zscore"]) is None:
        votes["mean_reversion"] = "inactive"
    else:
        long_mr = bool(
            float(row["rsi2"]) < 10
            and close > float(row["bb_lower"])
            and float(row["zscore"]) < -2
        )
        short_mr = bool(
            float(row["rsi2"]) > 90
            and close < float(row["bb_upper"])
            and float(row["zscore"]) > 2
        )
        votes["mean_reversion"] = "long" if long_mr else "short" if short_mr else "inactive"

    if not volume_reliable or _safe(row["volume_avg20"]) in {None, 0}:
        votes["momentum_breakout"] = "unverifiable"
    else:
        ratio = float(row["volume"]) / float(row["volume_avg20"])
        votes["momentum_breakout"] = "inactive"
        if (
            _safe(row["swing_high"]) is not None
            and close > float(row["swing_high"])
            and ratio > 1.5
            and bool(row["obv_rising"])
        ):
            votes["momentum_breakout"] = "long"
        elif (
            _safe(row["swing_low"]) is not None
            and close < float(row["swing_low"])
            and ratio > 1.5
            and bool(row["obv_falling"])
        ):
            votes["momentum_breakout"] = "short"
    return votes


def _metrics(trades: list[dict[str, Any]], equity: pd.Series) -> dict[str, Any]:
    if not trades:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "expectancy_r": None,
            "expectancy_currency": None,
            "profit_factor": None,
            "average_win": None,
            "average_loss": None,
            "max_drawdown_pct": 0.0,
            "sharpe_daily_annualized": None,
            "sortino_daily_annualized": None,
            "cagr_pct": None,
            "total_return_pct": 0.0,
            "final_equity": None,
            "r_multiple_distribution": {},
            "in_sample": True,
            "note": "No completed trades.",
        }
    pnls = np.array([float(item["pnl"]) for item in trades])
    rs = np.array([float(item["r_multiple"]) for item in trades])
    wins = pnls[pnls > 0]
    losses = pnls[pnls < 0]
    gross_profit = float(wins.sum()) if len(wins) else 0.0
    gross_loss = float(-losses.sum()) if len(losses) else 0.0
    drawdown = equity / equity.cummax() - 1.0
    returns = equity.pct_change().dropna()
    sharpe = (
        float(returns.mean() / returns.std(ddof=1) * math.sqrt(252))
        if len(returns) > 2 and returns.std(ddof=1) > 0
        else None
    )
    downside = returns[returns < 0]
    sortino = (
        float(returns.mean() / downside.std(ddof=1) * math.sqrt(252))
        if len(downside) > 2 and downside.std(ddof=1) > 0
        else None
    )
    first, last = equity.index[0], equity.index[-1]
    years = max((last - first).days / 365.25, 1e-9) if hasattr(last, "days") else None
    cagr = (
        float((equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1) * 100
        if years and equity.iloc[0] > 0
        else None
    )
    buckets = pd.cut(rs, bins=[-np.inf, -2, -1, 0, 1, 2, np.inf]).value_counts()
    return {
        "trades": len(trades),
        "wins": int(len(wins)),
        "losses": int(len(losses)),
        "win_rate": round(float((pnls > 0).mean()), 4),
        "expectancy_r": round(float(rs.mean()), 4),
        "expectancy_currency": round(float(pnls.mean()), 2),
        "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss > 0 else None,
        "average_win": round(float(wins.mean()), 2) if len(wins) else None,
        "average_loss": round(float(losses.mean()), 2) if len(losses) else None,
        "max_drawdown_pct": round(float(-drawdown.min()) * 100, 4),
        "sharpe_daily_annualized": None if sharpe is None else round(sharpe, 4),
        "sortino_daily_annualized": None if sortino is None else round(sortino, 4),
        "cagr_pct": None if cagr is None else round(cagr, 4),
        "total_return_pct": round(float(equity.iloc[-1] / equity.iloc[0] - 1) * 100, 4),
        "final_equity": round(float(equity.iloc[-1]), 2),
        "r_multiple_distribution": {
            str(index): int(count) for index, count in buckets.items()
        },
        "in_sample": True,
        "note": "Historical sample statistics; not a forecast of future accuracy.",
    }


def _group_metrics(trades: list[dict[str, Any]], key: str) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for trade in trades:
        value = trade.get(key)
        if isinstance(value, list):
            value = "+".join(sorted(value)) or "none"
        groups.setdefault(str(value), []).append(trade)
    out: dict[str, Any] = {}
    for name, items in groups.items():
        rs = [float(item["r_multiple"]) for item in items]
        pnls = [float(item["pnl"]) for item in items]
        out[name] = {
            "trades": len(items),
            "win_rate": round(float(np.mean([r > 0 for r in rs])), 4) if rs else None,
            "expectancy_r": round(float(np.mean(rs)), 4) if rs else None,
            "total_pnl": round(float(np.sum(pnls)), 2),
        }
    return out


def run_engine_backtest(
    df: pd.DataFrame,
    *,
    config: EngineBacktestConfig | None = None,
    volume_reliable: bool = True,
    label: str = "full_sample",
) -> dict[str, Any]:
    config = config or EngineBacktestConfig()
    frame = _prepare(df, config)
    if len(frame) <= config.warmup + 5:
        return {
            "label": label,
            "available": False,
            "reason": f"Need more than {config.warmup + 5} bars; got {len(frame)}.",
            "config": asdict(config),
        }

    cost_rate = (config.cost_bps_per_side + config.slippage_bps) / 10_000.0
    capital = float(config.initial_capital)
    cash = capital
    position: dict[str, Any] | None = None
    trades: list[dict[str, Any]] = []
    equity_points: list[tuple[pd.Timestamp, float]] = []

    for index in range(config.warmup, len(frame) - 1):
        row = frame.iloc[index]
        timestamp = pd.Timestamp(row["timestamp"])

        if position is not None:
            bars_held = index - position["entry_index"]
            high = float(row["high"])
            low = float(row["low"])
            close = float(row["close"])
            if position["side"] == "long":
                position["mfe"] = max(position["mfe"], high - position["entry_price"])
                if low <= position["stop"]:
                    exit_price = min(float(row["open"]), position["stop"])
                    reason = "stop_loss"
                elif high >= position["target"]:
                    exit_price = max(float(row["open"]), position["target"])
                    reason = "target"
                elif (
                    position.get("turtle_system") == 1
                    and close < float(row["turtle_exit_low_10"])
                ):
                    exit_price = close
                    reason = "turtle_system_1_exit"
                elif (
                    position.get("turtle_system") == 2
                    and close < float(row["turtle_exit_low_20"])
                ):
                    exit_price = close
                    reason = "turtle_system_2_exit"
                elif position.get("mean_reversion") and close >= float(row["bb_middle"]):
                    exit_price = close
                    reason = "mean_reversion_target"
                elif bars_held >= config.time_stop_bars and position["mfe"] < position["atr"]:
                    exit_price = close
                    reason = "time_stop"
                elif bars_held >= config.max_bars_in_trade:
                    exit_price = close
                    reason = "max_bars"
                else:
                    exit_price = None
                    reason = None
            else:
                position["mfe"] = max(position["mfe"], position["entry_price"] - low)
                if high >= position["stop"]:
                    exit_price = max(float(row["open"]), position["stop"])
                    reason = "stop_loss"
                elif low <= position["target"]:
                    exit_price = min(float(row["open"]), position["target"])
                    reason = "target"
                elif (
                    position.get("turtle_system") == 1
                    and close > float(row["turtle_exit_high_10"])
                ):
                    exit_price = close
                    reason = "turtle_system_1_exit"
                elif (
                    position.get("turtle_system") == 2
                    and close > float(row["turtle_exit_high_20"])
                ):
                    exit_price = close
                    reason = "turtle_system_2_exit"
                elif position.get("mean_reversion") and close <= float(row["bb_middle"]):
                    exit_price = close
                    reason = "mean_reversion_target"
                elif bars_held >= config.time_stop_bars and position["mfe"] < position["atr"]:
                    exit_price = close
                    reason = "time_stop"
                elif bars_held >= config.max_bars_in_trade:
                    exit_price = close
                    reason = "max_bars"
                else:
                    exit_price = None
                    reason = None

            if exit_price is not None:
                if position["side"] == "long":
                    fill = float(exit_price) * (1.0 - cost_rate)
                    pnl = (fill - position["entry_price"]) * position["quantity"]
                else:
                    fill = float(exit_price) * (1.0 + cost_rate)
                    pnl = (position["entry_price"] - fill) * position["quantity"]
                cash += position["entry_cost"] + pnl
                risk_amount = position["risk_amount"]
                trades.append(
                    {
                        **position,
                        "exit_index": index,
                        "exit_time": timestamp.isoformat(),
                        "exit_price": round(fill, 4),
                        "exit_reason": reason,
                        "pnl": round(pnl, 2),
                        "r_multiple": round(pnl / risk_amount, 4) if risk_amount > 0 else 0.0,
                        "bars_held": bars_held,
                    }
                )
                position = None

        # Signals use this completed bar; the fill is the NEXT bar's open.
        if position is None:
            votes = _bar_votes(row, volume_reliable=volume_reliable)
            long_votes = [name for name, vote in votes.items() if vote == "long"]
            short_votes = [name for name, vote in votes.items() if vote == "short"]
            side = "long" if len(long_votes) >= 2 else "short" if len(short_votes) >= 2 else None
            if side is not None:
                next_row = frame.iloc[index + 1]
                entry = float(next_row["open"])
                atr_value = _safe(row["atr"])
                if atr_value and atr_value > 0:
                    engine = "turtle" if "turtle_trend" in (long_votes + short_votes) else "mean_reversion"
                    multiplier = (
                        config.stop_atr_trend if engine == "turtle" else config.stop_atr_mean_reversion
                    )
                    stop = (
                        entry - multiplier * atr_value
                        if side == "long"
                        else entry + multiplier * atr_value
                    )
                    risk_per_unit = abs(entry - stop)
                    risk_amount = cash * config.risk_per_trade_pct / 100.0
                    quantity = int(math.floor(risk_amount / risk_per_unit)) if risk_per_unit > 0 else 0
                    if quantity > 0 and quantity * entry <= cash:
                        entry_fill = entry * (1.0 + cost_rate if side == "long" else 1.0 - cost_rate)
                        target = (
                            entry_fill + config.target_r_multiple * risk_per_unit
                            if side == "long"
                            else entry_fill - config.target_r_multiple * risk_per_unit
                        )
                        position = {
                            "side": side,
                            "signal_index": index,
                            "entry_index": index + 1,
                            "entry_time": pd.Timestamp(next_row["timestamp"]).isoformat(),
                            "entry_price": entry_fill,
                            "entry_cost": quantity * entry_fill,
                            "stop": stop,
                            "target": target,
                            "quantity": quantity,
                            "risk_per_unit": risk_per_unit,
                            "risk_amount": quantity * risk_per_unit,
                            "atr": atr_value,
                            "mfe": 0.0,
                            "engines": long_votes + short_votes,
                            "regime": classify_adx(_safe(row["adx"]))["classification"],
                            "turtle_system": (
                                1
                                if (
                                    side == "long"
                                    and _safe(row["prior_high_20"]) is not None
                                    and float(row["close"]) > float(row["prior_high_20"])
                                )
                                or (
                                    side == "short"
                                    and _safe(row["prior_low_20"]) is not None
                                    and float(row["close"]) < float(row["prior_low_20"])
                                )
                                else 2
                            )
                            if engine == "turtle"
                            else None,
                            "mean_reversion": engine == "mean_reversion",
                        }
                        cash -= position["entry_cost"]

        # Mark-to-market equity for drawdown/Sharpe.
        marked = cash
        if position is not None:
            marked += position["quantity"] * float(row["close"])
        equity_points.append((timestamp, marked))

    equity = pd.Series(
        {timestamp: value for timestamp, value in equity_points}, dtype=float
    ).sort_index()
    metrics = _metrics(trades, equity)
    return {
        "label": label,
        "available": True,
        "config": asdict(config),
        "period": {
            "start": pd.Timestamp(frame["timestamp"].iloc[0]).isoformat(),
            "end": pd.Timestamp(frame["timestamp"].iloc[-1]).isoformat(),
            "bars": int(len(frame)),
        },
        "data_note": (
            "Signals on completed bars; next-open fills; stop checked before target on the same bar."
        ),
        "volume_reliable": volume_reliable,
        "metrics": metrics,
        "by_engine": _group_metrics(trades, "engines"),
        "by_regime": _group_metrics(trades, "regime"),
        "trades": trades[-200:],
        "limitations": [
            "Single-instrument, long/short, one position at a time.",
            "Trade-level costs are modelled with bps; taxes and spreads are approximations.",
            "Sample statistics describe this period only; they do not predict future accuracy.",
            "Intraday results depend on the provider's short history.",
        ],
    }
