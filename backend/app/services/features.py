"""Shared feature builder used by backend inference (kept dependency-light)."""
from __future__ import annotations

import numpy as np
import pandas as pd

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


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["return_1"] = out["close"].pct_change(1)
    out["return_3"] = out["close"].pct_change(3)
    out["return_12"] = out["close"].pct_change(12)
    out["sma_12"] = out["close"].rolling(12).mean()
    out["sma_36"] = out["close"].rolling(36).mean()
    out["ema_12"] = out["close"].ewm(span=12, adjust=False).mean()
    out["ema_36"] = out["close"].ewm(span=36, adjust=False).mean()

    delta = out["close"].diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    out["rsi_14"] = 100 - (100 / (1 + rs))

    ema_fast = out["close"].ewm(span=12, adjust=False).mean()
    ema_slow = out["close"].ewm(span=26, adjust=False).mean()
    out["macd"] = ema_fast - ema_slow
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False).mean()
    out["macd_hist"] = out["macd"] - out["macd_signal"]

    if "volume" in out.columns:
        out["vol_change_1"] = out["volume"].pct_change(1)
        out["vol_roll_mean_12"] = out["volume"].rolling(12).mean()
    else:
        out["vol_change_1"] = 0.0
        out["vol_roll_mean_12"] = 0.0

    if "high" in out.columns and "low" in out.columns:
        out["hl_range_pct"] = (out["high"] - out["low"]) / out["close"].replace(0, np.nan)
    else:
        out["hl_range_pct"] = 0.0

    return out.dropna(subset=[c for c in FEATURE_COLUMNS if c in out.columns]).copy()
