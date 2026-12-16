"""Unit tests for walk-forward/backtest logic using synthetic data (no network)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ml.src.backtest import _max_drawdown_pct, _total_return_pct
from ml.src.features import make_train_dataset
from ml.src.train import _directional_accuracy, _mape, _rmse


def _synthetic_ohlcv(n: int = 800, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    # random-walk close prices (realistic-ish, deterministic)
    steps = rng.normal(loc=0.02, scale=0.3, size=n)
    close = 150.0 + np.cumsum(steps)
    close = np.maximum(close, 10.0)
    ts = pd.date_range("2026-01-01 09:30:00+00:00", periods=n, freq="5min")
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": close - rng.uniform(0.0, 0.2, size=n),
            "high": close + rng.uniform(0.0, 0.4, size=n),
            "low": close - rng.uniform(0.0, 0.4, size=n),
            "close": close,
            "volume": (1000 + rng.integers(0, 500, size=n)).astype(float),
        }
    )
    return df


def test_mape_basic() -> None:
    y_true = np.array([100.0, 200.0])
    y_pred = np.array([110.0, 190.0])
    # |10/100|=0.1, |10/200|=0.05 => mean=0.075 => 7.5%
    assert abs(_mape(y_true, y_pred) - 7.5) < 1e-9


def test_rmse_basic() -> None:
    y_true = np.array([1.0, 2.0, 3.0])
    y_pred = np.array([1.0, 2.0, 4.0])
    assert abs(_rmse(y_true, y_pred) - np.sqrt(1 / 3)) < 1e-9


def test_directional_accuracy() -> None:
    last_close = np.array([100, 100, 100, 100], dtype=float)
    y_true = np.array([101,  99, 101,  99], dtype=float)  # up, down, up, down
    y_pred = np.array([102,  98,  98, 101], dtype=float)  # up, down, down, up
    # 2 of 4 correct
    assert abs(_directional_accuracy(last_close, y_true, y_pred) - 50.0) < 1e-9


def test_total_return_pct_non_overlapping() -> None:
    # two sequential (non-overlapping) trade returns: +10% then -5%
    returns = np.array([0.10, -0.05])
    # compounded total = (1.1 * 0.95 - 1) * 100 = 4.5%
    assert abs(_total_return_pct(returns) - 4.5) < 1e-9


def test_max_drawdown_pct() -> None:
    # +10%, -10%, -10% => equity 1.1, 0.99, 0.891; peak 1.1 then 1.1 then 1.1; dd min = (0.891-1.1)/1.1 = -19%
    returns = np.array([0.10, -0.10, -0.10])
    assert abs(_max_drawdown_pct(returns) - (-19.0)) < 1e-9


def test_non_overlapping_trade_count_synthetic_series() -> None:
    # 96 bars in test slice, 12-bar horizon => trades at indices 0,12,24,36,48,60,72,84 = exactly 8 trades
    test_len = 96
    horizon_bars = 12
    trade_indices = list(range(0, test_len, horizon_bars))
    assert trade_indices == [0, 12, 24, 36, 48, 60, 72, 84]
    assert len(trade_indices) == 8
    # 100 bars yields 9 entry points (0..96) with the same non-overlapping 12-bar step
    assert len(list(range(0, 100, 12))) == 9


def test_time_ordered_80_20_split_no_overlap_synthetic() -> None:
    # Synthetic deterministic dataset (no network). Ensure split is time-ordered (all train before test).
    df = _synthetic_ohlcv(n=800, seed=42)

    X, _y, data = make_train_dataset(df, horizon_bars=12)
    assert len(X) > 100
    split_idx = int(len(X) * 0.8)
    X_train, X_test = X.iloc[:split_idx], X.iloc[split_idx:]
    train_idx = X_train.index.to_numpy()
    test_idx = X_test.index.to_numpy()

    # all train indices come before all test indices (time-ordered, no overlap)
    assert len(train_idx) > 0
    assert len(test_idx) > 0
    assert int(train_idx.max()) < int(test_idx.min())
    # also verify chronological timestamps
    train_ts = data.iloc[:split_idx]["timestamp"]
    test_ts = data.iloc[split_idx:]["timestamp"]
    assert train_ts.max() < test_ts.min()

    # non-overlapping trade count for the resulting holdout size
    horizon_bars = 12
    trade_indices = list(range(0, len(X_test), horizon_bars))
    assert len(trade_indices) == (len(X_test) + horizon_bars - 1) // horizon_bars
    # no overlaps: next entry is exactly horizon bars later
    assert all(b - a == horizon_bars for a, b in zip(trade_indices, trade_indices[1:], strict=False))
