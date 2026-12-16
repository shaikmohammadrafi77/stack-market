"""Simple backtest: model-direction strategy vs buy-and-hold (educational).

Strategy (simplified, NON-OVERLAPPING, LEAKAGE-FREE HOLDOUT):
- Time-ordered split: first 80% train, last 20% holdout test.
- A fresh model is trained on the first 80% only (same leakage-free approach as evaluate.py).
- The saved all-data artifact (ml/artifacts/model.joblib) is NOT used for backtest decisions.
- Evaluate every 12 bars (1-hour horizon) on the holdout only. At each decision point:
  - if model predicts 1h-ahead close > current close: go long for next 12 bars
  - else stay flat for next 12 bars
- Trades do NOT overlap. Each trade holds exactly one 12-bar horizon.
- Transaction cost is applied when position changes (turnover proxy, bps).

This is still a simplified educational backtest (not a production trading simulator).
"""
from __future__ import annotations

import argparse
import json
from typing import Any

import numpy as np

from .features import FEATURE_COLUMNS, HORIZON_BARS, make_train_dataset
from .ingest import download_ohlcv, get_ingest_metadata
from .train import _build_model


def _max_drawdown_pct(returns: np.ndarray) -> float:
    r = np.asarray(returns, dtype=float)
    if len(r) == 0:
        return 0.0
    equity = np.cumprod(1.0 + r)
    peak = np.maximum.accumulate(equity)
    dd = (equity - peak) / np.where(peak == 0, 1.0, peak)
    return float(dd.min() * 100)


def _total_return_pct(returns: np.ndarray) -> float:
    r = np.asarray(returns, dtype=float)
    if len(r) == 0:
        return 0.0
    return float((np.prod(1.0 + r) - 1.0) * 100)


def backtest(
    ticker: str = "AAPL",
    period: str = "60d",
    interval: str = "5m",
    horizon_bars: int = HORIZON_BARS,
    cost_bps: float = 5.0,
) -> dict[str, Any]:
    """Run a leakage-free non-overlapping holdout backtest on the last 20% of rows."""
    df = download_ohlcv(ticker=ticker, period=period, interval=interval)
    data_meta = get_ingest_metadata(df, ticker=ticker, period=period, interval=interval)
    X, y, data = make_train_dataset(df, horizon_bars=horizon_bars)

    split = int(len(X) * 0.8)
    X_train, y_train = X.iloc[:split], y.iloc[:split]
    X_test = X.iloc[split:]
    test = data.iloc[split:].copy()

    # Leakage-free: train fresh model on first 80% only (same approach as evaluate.py).
    model = _build_model(random_state=42)
    model.fit(X_train[FEATURE_COLUMNS].astype(float), y_train.astype(float))
    pred = np.asarray(model.predict(X_test[FEATURE_COLUMNS].astype(float)), dtype=float)

    last_close = test["close"].to_numpy(dtype=float)
    future_close = test["target_close_1h"].to_numpy(dtype=float)

    # Non-overlapping trades: enter at 0, horizon_bars, 2*horizon_bars, ...
    trade_indices = list(range(0, len(test), horizon_bars))
    per_trade: list[dict[str, Any]] = []
    prev_signal = 0.0
    strat_returns: list[float] = []
    bh_returns: list[float] = []
    total_costs = 0.0

    for n, i in enumerate(trade_indices, start=1):
        entry = float(last_close[i])
        exit_ = float(future_close[i])
        p = float(pred[i])
        signal = 1.0 if p > entry else 0.0
        market_ret = (exit_ / entry) - 1.0

        turnover = abs(signal - prev_signal)
        cost = turnover * (cost_bps / 10000.0)
        strat_ret = (signal * market_ret) - cost

        # Buy-and-hold benchmark over the same non-overlapping horizon intervals:
        # enter once at first trade and remain long (turnover cost only on first entry).
        bh_turnover = 1.0 if n == 1 else 0.0
        bh_cost = bh_turnover * (cost_bps / 10000.0)
        bh_ret = market_ret - bh_cost

        prev_signal = signal
        total_costs += cost
        strat_returns.append(strat_ret)
        bh_returns.append(bh_ret)
        per_trade.append(
            {
                "trade": n,
                "entry_index_in_test": int(i),
                "entry_close": round(entry, 6),
                "exit_close_1h": round(exit_, 6),
                "predicted_close_1h": round(p, 6),
                "signal_long": int(signal),
                "market_return_pct": round(market_ret * 100, 6),
                "strategy_return_pct_after_cost": round(strat_ret * 100, 6),
                "buy_hold_return_pct_after_cost": round(bh_ret * 100, 6),
                "cost_pct": round(cost * 100, 6),
            }
        )

    strat_arr = np.asarray(strat_returns, dtype=float)
    bh_arr = np.asarray(bh_returns, dtype=float)
    result = {
        "ticker": ticker.upper(),
        "evaluation_model": "xgboost-1h-close-v1_fresh_train80_holdout20",
        "model_artifact_used_for_backtest": None,
        "interval": interval,
        "horizon_bars": horizon_bars,
        "data_window": data_meta,
        "split": {
            "type": "time_ordered_holdout",
            "train_rows": int(len(X_train)),
            "test_rows": int(len(X_test)),
            "train_fraction": 0.8,
            "note": "Fresh model trained on first 80% only; backtested on last 20% holdout only. No shuffle. Saved all-data artifact NOT used.",
        },
        "rows_test": int(len(test)),
        "evaluation_mode": "holdout_only_non_overlapping_12_bar_trades",
        "cost_bps_per_turnover": float(cost_bps),
        "number_of_trades": int(len(per_trade)),
        "per_trade_returns": per_trade,
        "strategy": {
            "total_return_pct": round(_total_return_pct(strat_arr), 6),
            "max_drawdown_pct": round(_max_drawdown_pct(strat_arr), 6),
            "total_cost_pct": round(total_costs * 100, 6),
        },
        "buy_hold": {
            "total_return_pct": round(_total_return_pct(bh_arr), 6),
            "max_drawdown_pct": round(_max_drawdown_pct(bh_arr), 6),
            "total_cost_pct": round(((cost_bps / 10000.0) * 100), 6),  # one entry
        },
        "beats_buy_hold_total_return": bool(_total_return_pct(strat_arr) > _total_return_pct(bh_arr)),
        "note": (
            "Holdout-only, leakage-free educational backtest. Fresh model trained on first 80% only; "
            "evaluated on last 20% only using non-overlapping 12-bar (1h) trades. "
            "No overlapping returns are compounded. Transaction costs are approximated as bps of turnover."
        ),
    }
    return result


def main() -> None:
    p = argparse.ArgumentParser(description="Run a leakage-free holdout backtest (fresh train80/test20 model).")
    p.add_argument("--ticker", default="AAPL")
    p.add_argument("--period", default="60d")
    p.add_argument("--cost-bps", type=float, default=5.0)
    args = p.parse_args()
    print(json.dumps(backtest(args.ticker, period=args.period, cost_bps=args.cost_bps), indent=2))


if __name__ == "__main__":
    main()
