"""Evaluate a model on a time-ordered holdout slice and print metrics.

This is a secondary check (last 20% of trainable rows) that complements the
walk-forward metrics saved during training.

IMPORTANT: For a leakage-free holdout, this script fits a fresh model on the
first 80% only and evaluates on the last 20%. The saved artifact model may have
been trained on all rows (including the holdout) for deployment/demo purposes,
so loading it here would leak holdout data.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.metrics import mean_absolute_error, mean_squared_error

from .features import FEATURE_COLUMNS, HORIZON_BARS, make_train_dataset, naive_last_close_prediction
from .ingest import download_ohlcv, get_ingest_metadata
from .train import _build_model


def _mape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    denom = np.where(np.abs(y_true) < 1e-8, 1e-8, np.abs(y_true))
    return float(np.mean(np.abs((y_true - y_pred) / denom)) * 100)


def _rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(mean_squared_error(y_true, y_pred)))


def _directional_accuracy(last_close: np.ndarray, y_true: np.ndarray, y_pred: np.ndarray) -> float:
    actual_dir = np.sign(np.asarray(y_true, dtype=float) - np.asarray(last_close, dtype=float))
    pred_dir = np.sign(np.asarray(y_pred, dtype=float) - np.asarray(last_close, dtype=float))
    return float((actual_dir == pred_dir).mean() * 100)


def evaluate(
    model_path: str = "ml/artifacts/model.joblib",
    ticker: str = "AAPL",
    period: str = "60d",
    interval: str = "5m",
    horizon_bars: int = HORIZON_BARS,
) -> dict[str, Any]:
    """Evaluate against naive baseline on a leakage-free time-ordered holdout slice."""
    model_path_p = Path(model_path)
    saved_model_name = None
    if model_path_p.exists():
        try:
            saved = joblib.load(model_path_p)
            saved_model_name = getattr(saved, "model_name", model_path_p.stem)
        except Exception:
            saved_model_name = None

    df = download_ohlcv(ticker=ticker, period=period, interval=interval)
    data_meta = get_ingest_metadata(df, ticker=ticker, period=period, interval=interval)
    X, y, data = make_train_dataset(df, horizon_bars=horizon_bars)

    # Time-ordered holdout: last 20%.
    split = int(len(X) * 0.8)
    X_train, y_train = X.iloc[:split], y.iloc[:split]
    X_test, y_test = X.iloc[split:], y.iloc[split:]
    test_rows = data.iloc[split:].copy()
    last_close = test_rows["close"].astype(float).to_numpy()
    y_true = y_test.to_numpy(dtype=float)

    # Leakage-free: fit a fresh model on train split only.
    model = _build_model(random_state=42)
    model.fit(X_train[FEATURE_COLUMNS].astype(float), y_train.astype(float))
    pred = np.asarray(model.predict(X_test[FEATURE_COLUMNS].astype(float)), dtype=float)
    baseline = naive_last_close_prediction(last_close)

    result = {
        "ticker": ticker.upper(),
        "model_path": str(model_path_p),
        "saved_model_name": saved_model_name,
        "evaluation_model": "xgboost-1h-close-v1_fresh_train80_holdout20",
        "interval": interval,
        "horizon_bars": horizon_bars,
        "data_window": data_meta,
        "split": {
            "type": "time_ordered_holdout",
            "train_rows": int(len(X_train)),
            "test_rows": int(len(X_test)),
            "train_fraction": 0.8,
            "note": "Fresh model trained on first 80% only; evaluated on last 20%. No shuffle.",
        },
        "rows_downloaded": int(len(df)),
        "rows_trainable": int(len(X)),
        "rows_test": int(len(X_test)),
        "mae": float(mean_absolute_error(y_true, pred)),
        "rmse": _rmse(y_true, pred),
        "mape": _mape(y_true, pred),
        "directional_accuracy": _directional_accuracy(last_close, y_true, pred),
        "baseline_mae": float(mean_absolute_error(y_true, baseline)),
        "baseline_rmse": _rmse(y_true, baseline),
        "baseline_mape": _mape(y_true, baseline),
        "baseline_directional_accuracy": "n/a (naive last-close predicts no direction; not comparable)",
    }
    result["beats_baseline_mae"] = bool(result["mae"] < result["baseline_mae"])
    result["beats_baseline_rmse"] = bool(result["rmse"] < result["baseline_rmse"])
    result["beats_baseline_mape"] = bool(result["mape"] < result["baseline_mape"])
    result["beats_baseline_directional_accuracy"] = "n/a"
    return result


def main() -> None:
    p = argparse.ArgumentParser(description="Evaluate model on a time-ordered holdout.")
    p.add_argument("--model-path", default="ml/artifacts/model.joblib")
    p.add_argument("--ticker", default="AAPL")
    p.add_argument("--period", default="60d")
    args = p.parse_args()
    print(json.dumps(evaluate(args.model_path, args.ticker, period=args.period), indent=2))


if __name__ == "__main__":
    main()
