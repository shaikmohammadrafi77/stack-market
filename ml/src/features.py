"""Feature engineering for 5-minute OHLCV bars.

Target: next-1-hour close = close shifted -12 bars (12 * 5m = 60m).

Leakage rules:
- Features use only current/past data (rolling/ewm/shift with positive lags).
- The target is future-looking and is ONLY used for training/evaluation labels.
- Rows with missing feature values are dropped after feature computation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Feature columns used by the model. Keep this list explicit so training/inference match.
FEATURE_COLUMNS = [
    "return_1",
    "return_3",
    "return_12",
    "sma_12",
    "sma_36",
    "ema_12",
    "ema_36",
    "rsi_14",
    "macd",
    "macd_signal",
    "macd_hist",
    "vol_change_1",
    "vol_roll_mean_12",
    "hl_range_pct",
]

TARGET_COLUMN = "target_close_1h"
HORIZON_BARS = 12  # 12 * 5 minutes = 1 hour


def build_features(df: pd.DataFrame, horizon_bars: int = HORIZON_BARS) -> pd.DataFrame:
    """Create model features from OHLCV data.

    The returned frame includes FEATURE_COLUMNS, `close`, `timestamp` (if present),
    and `target_close_1h` (may contain NaN for the most recent rows).
    """
    if "close" not in df.columns:
        raise ValueError("Input dataframe must contain a 'close' column")

    out = df.copy().sort_values("timestamp").reset_index(drop=True) if "timestamp" in df.columns else df.copy()

    # Price-return features (past-only).
    out["return_1"] = out["close"].pct_change(1)
    out["return_3"] = out["close"].pct_change(3)
    out["return_12"] = out["close"].pct_change(12)

    # Trend features.
    out["sma_12"] = out["close"].rolling(window=12, min_periods=12).mean()
    out["sma_36"] = out["close"].rolling(window=36, min_periods=36).mean()
    out["ema_12"] = out["close"].ewm(span=12, adjust=False).mean()
    out["ema_36"] = out["close"].ewm(span=36, adjust=False).mean()

    # RSI (14 periods) using rolling means of gains/losses.
    delta = out["close"].diff()
    gain = delta.clip(lower=0).rolling(window=14, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).rolling(window=14, min_periods=14).mean()
    rs = gain / loss.replace(0, np.nan)
    out["rsi_14"] = 100 - (100 / (1 + rs))

    # MACD (12/26/9), standard EMA-based definition.
    ema_fast = out["close"].ewm(span=12, adjust=False).mean()
    ema_slow = out["close"].ewm(span=26, adjust=False).mean()
    out["macd"] = ema_fast - ema_slow
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False).mean()
    out["macd_hist"] = out["macd"] - out["macd_signal"]

    # Volume features (past-only). If volume is missing, use safe defaults.
    if "volume" in out.columns:
        vol = pd.to_numeric(out["volume"], errors="coerce")
        out["vol_change_1"] = vol.pct_change(1)
        out["vol_roll_mean_12"] = vol.rolling(window=12, min_periods=12).mean()
    else:
        out["vol_change_1"] = 0.0
        out["vol_roll_mean_12"] = 0.0

    # Intrabar range feature.
    if "high" in out.columns and "low" in out.columns:
        out["hl_range_pct"] = (out["high"] - out["low"]) / out["close"].replace(0, np.nan)
    else:
        out["hl_range_pct"] = 0.0

    # Future label (1 hour ahead). This is NOT a feature.
    out[TARGET_COLUMN] = out["close"].shift(-horizon_bars)

    # Guard against infinities from pct-change/division edge cases (e.g., zero volume).
    out = out.replace([np.inf, -np.inf], np.nan)

    # Drop rows where features are incomplete. Keep target NaNs only for inference rows.
    out = out.dropna(subset=FEATURE_COLUMNS).copy()
    return out


def make_train_dataset(df: pd.DataFrame, horizon_bars: int = HORIZON_BARS) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame]:
    """Return (X, y, full_feature_frame) for supervised training.

    Only rows with a known future target are included.
    """
    feat = build_features(df, horizon_bars=horizon_bars)
    train_df = feat.dropna(subset=[TARGET_COLUMN]).copy()
    if train_df.empty:
        raise ValueError("No training rows available after feature/target creation.")
    X = train_df[FEATURE_COLUMNS].astype(float)
    y = train_df[TARGET_COLUMN].astype(float)
    return X, y, train_df


def naive_last_close_prediction(last_close: pd.Series | np.ndarray | float) -> np.ndarray:
    """Baseline: predict the next-1-hour close as the last observed close."""
    arr = np.asarray(last_close, dtype=float)
    return arr.copy()
