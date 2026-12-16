"""Unit tests for feature engineering.

These tests use synthetic data only (no network calls).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ml.src.features import (
    FEATURE_COLUMNS,
    HORIZON_BARS,
    TARGET_COLUMN,
    build_features,
    make_train_dataset,
    naive_last_close_prediction,
)


def _make_synthetic_ohlcv(rows: int = 120) -> pd.DataFrame:
    """Create deterministic synthetic OHLCV data for tests."""
    rng = np.arange(rows, dtype=float)
    close = 100.0 + rng * 0.1 + np.sin(rng / 3.0)
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=rows, freq="5min", tz="UTC"),
            "open": close - 0.05,
            "high": close + 0.2,
            "low": close - 0.2,
            "close": close,
            "volume": 1000.0 + rng * 10.0,
        }
    )


def test_build_features_outputs_expected_columns() -> None:
    df = _make_synthetic_ohlcv(120)
    out = build_features(df, horizon_bars=HORIZON_BARS)

    assert not out.empty
    for col in FEATURE_COLUMNS:
        assert col in out.columns
    assert TARGET_COLUMN in out.columns
    assert "close" in out.columns
    assert "timestamp" in out.columns


def test_target_is_future_close_shifted_by_horizon() -> None:
    df = _make_synthetic_ohlcv(120)
    out = build_features(df, horizon_bars=12)

    # For rows where target exists, it must equal close shifted -12 bars.
    valid = out.dropna(subset=[TARGET_COLUMN]).iloc[:5]
    for idx in valid.index:
        # find original position by timestamp to be explicit
        ts = out.loc[idx, "timestamp"]
        original_pos = df.index[df["timestamp"] == ts][0]
        expected = float(df.loc[original_pos + 12, "close"])
        assert float(out.loc[idx, TARGET_COLUMN]) == expected


def test_make_train_dataset_excludes_rows_without_target() -> None:
    df = _make_synthetic_ohlcv(120)
    X, y, train_df = make_train_dataset(df, horizon_bars=12)

    assert len(X) == len(y) == len(train_df)
    assert not y.isna().any()
    # Last 12 rows cannot have a 1h-ahead target.
    assert len(train_df) < len(df)
    assert list(X.columns) == FEATURE_COLUMNS


def test_no_future_looking_feature_columns() -> None:
    # The feature builder should not include the target as a feature.
    assert TARGET_COLUMN not in FEATURE_COLUMNS


def test_naive_baseline_returns_last_close() -> None:
    last_close = np.array([100.0, 101.5, 99.25])
    pred = naive_last_close_prediction(last_close)
    assert np.allclose(pred, last_close)
    # Ensure copy (not same object)
    assert pred is not last_close
