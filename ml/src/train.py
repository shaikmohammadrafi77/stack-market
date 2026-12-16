"""Walk-forward training for a 1h-ahead close predictor.

This module compares:
- Baseline: naive "last observed close" predictor
- Model: XGBoost regressor (walk-forward validated)

The script saves:
- ml/artifacts/model.joblib (trained model + metadata attributes)
- ml/artifacts/metrics.json (data window, fold metrics, baseline comparison)
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.metrics import mean_absolute_error, mean_squared_error
from xgboost import XGBRegressor

from .features import FEATURE_COLUMNS, HORIZON_BARS, make_train_dataset, naive_last_close_prediction
from .ingest import download_ohlcv, get_ingest_metadata


@dataclass
class FoldMetrics:
    fold: int
    train_rows: int
    test_rows: int
    mae: float
    rmse: float
    mape: float
    directional_accuracy: float
    baseline_mae: float
    baseline_rmse: float
    baseline_mape: float
    baseline_directional_accuracy: str


def _mape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    denom = np.where(np.abs(y_true) < 1e-8, 1e-8, np.abs(y_true))
    return float(np.mean(np.abs((y_true - y_pred) / denom)) * 100)


def _rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(mean_squared_error(y_true, y_pred)))


def _directional_accuracy(last_close: np.ndarray, y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Percent of samples where predicted direction matches actual direction."""
    actual_dir = np.sign(np.asarray(y_true, dtype=float) - np.asarray(last_close, dtype=float))
    pred_dir = np.sign(np.asarray(y_pred, dtype=float) - np.asarray(last_close, dtype=float))
    # Treat zeros as a valid "no-change" direction class.
    return float((actual_dir == pred_dir).mean() * 100)


def _build_model(random_state: int = 42) -> XGBRegressor:
    """Small, regularized XGBoost regressor for noisy financial data."""
    return XGBRegressor(
        n_estimators=300,
        max_depth=4,
        learning_rate=0.03,
        subsample=0.9,
        colsample_bytree=0.9,
        reg_alpha=0.0,
        reg_lambda=1.0,
        objective="reg:squarederror",
        random_state=random_state,
        n_jobs=1,
    )


def walk_forward_train(
    ticker: str = "AAPL",
    n_splits: int = 4,
    period: str = "60d",
    interval: str = "5m",
    horizon_bars: int = HORIZON_BARS,
) -> dict[str, Any]:
    """Train and evaluate XGBoost with time-ordered walk-forward splits.

    No random shuffling is used. Each fold trains on the earliest contiguous block
    and tests on the next contiguous block.
    """
    df = download_ohlcv(ticker=ticker, period=period, interval=interval)
    data_meta = get_ingest_metadata(df, ticker=ticker, period=period, interval=interval)

    X, y, train_df = make_train_dataset(df, horizon_bars=horizon_bars)
    if len(train_df) < 300:
        raise ValueError(
            f"Not enough rows for walk-forward training after feature/target creation ({len(train_df)} rows). "
            "Need more history or a shorter horizon."
        )

    # Simple expanding-window walk-forward: split into (n_splits + 1) contiguous chunks.
    fold_size = len(train_df) // (n_splits + 1)
    if fold_size < 50:
        raise ValueError(
            f"Walk-forward fold size is too small ({fold_size}). "
            "Reduce n_splits or use more data."
        )

    metrics: list[FoldMetrics] = []
    last_model: XGBRegressor | None = None

    for i in range(n_splits):
        train_end = fold_size * (i + 1)
        test_end = fold_size * (i + 2) if i < n_splits - 1 else len(train_df)
        train_slice = train_df.iloc[:train_end]
        test_slice = train_df.iloc[train_end:test_end]
        if len(test_slice) < 20 or len(train_slice) < 100:
            continue

        X_train = train_slice[FEATURE_COLUMNS].astype(float)
        y_train = train_slice["target_close_1h"].astype(float)
        X_test = test_slice[FEATURE_COLUMNS].astype(float)
        y_test = test_slice["target_close_1h"].astype(float)
        last_close = test_slice["close"].astype(float).to_numpy()
        y_true = y_test.to_numpy()

        model = _build_model(random_state=42 + i)
        model.fit(X_train, y_train)
        pred = np.asarray(model.predict(X_test), dtype=float)
        baseline = naive_last_close_prediction(last_close)

        metrics.append(
            FoldMetrics(
                fold=i + 1,
                train_rows=int(len(train_slice)),
                test_rows=int(len(test_slice)),
                mae=float(mean_absolute_error(y_true, pred)),
                rmse=_rmse(y_true, pred),
                mape=_mape(y_true, pred),
                directional_accuracy=_directional_accuracy(last_close, y_true, pred),
                baseline_mae=float(mean_absolute_error(y_true, baseline)),
                baseline_rmse=_rmse(y_true, baseline),
                baseline_mape=_mape(y_true, baseline),
                baseline_directional_accuracy="n/a (naive last-close predicts no direction)",
            )
        )
        last_model = model

    if last_model is None or not metrics:
        raise ValueError("Training failed to produce any valid walk-forward folds.")

    # Fit final model on all available labeled rows (still time-ordered; no shuffle).
    final_model = _build_model(random_state=42)
    final_model.fit(X.astype(float), y.astype(float))

    # Attach metadata for inference/loading convenience.
    final_model.model_name = "xgboost-1h-close-v1"  # type: ignore[attr-defined]
    final_model.feature_columns = FEATURE_COLUMNS  # type: ignore[attr-defined]
    final_model.target_column = "target_close_1h"  # type: ignore[attr-defined]
    final_model.horizon_bars = horizon_bars  # type: ignore[attr-defined]

    avg = {
        "mae": float(np.mean([m.mae for m in metrics])),
        "rmse": float(np.mean([m.rmse for m in metrics])),
        "mape": float(np.mean([m.mape for m in metrics])),
        "directional_accuracy": float(np.mean([m.directional_accuracy for m in metrics])),
        "baseline_mae": float(np.mean([m.baseline_mae for m in metrics])),
        "baseline_rmse": float(np.mean([m.baseline_rmse for m in metrics])),
        "baseline_mape": float(np.mean([m.baseline_mape for m in metrics])),
        "baseline_directional_accuracy": "n/a (naive last-close predicts no direction)",
    }
    avg["beats_baseline_mae"] = bool(avg["mae"] < avg["baseline_mae"])
    avg["beats_baseline_rmse"] = bool(avg["rmse"] < avg["baseline_rmse"])
    avg["beats_baseline_mape"] = bool(avg["mape"] < avg["baseline_mape"])
    avg["beats_baseline_directional_accuracy"] = "n/a"

    result: dict[str, Any] = {
        "run_utc": datetime.now(UTC).isoformat(),
        "ticker": ticker.upper(),
        "interval": interval,
        "horizon_bars": horizon_bars,
        "horizon_minutes": horizon_bars * 5,
        "rows_downloaded": int(len(df)),
        "rows_after_features": int(len(df) - 0),  # placeholder overwritten below
        "rows_trainable": int(len(train_df)),
        "feature_columns": FEATURE_COLUMNS,
        "model_name": "xgboost-1h-close-v1",
        "baseline_name": "naive_last_close",
        "walk_forward_splits": n_splits,
        "data_window": data_meta,
        "folds": [asdict(m) for m in metrics],
        "average": avg,
        "model": final_model,
    }
    # rows_after_features = rows with feature values (including tail rows without target)
    from .features import build_features  # local import to avoid circular concerns

    feat_df = build_features(df, horizon_bars=horizon_bars)
    result["rows_after_features"] = int(len(feat_df))
    return result


def save_artifacts(result: dict[str, Any], out_dir: str | Path = "ml/artifacts") -> dict[str, str]:
    """Save model.joblib and metrics.json to the output directory."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    model_path = out / "model.joblib"
    metrics_path = out / "metrics.json"

    joblib.dump(result["model"], model_path)

    payload = {k: v for k, v in result.items() if k != "model"}
    metrics_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {"model_path": str(model_path), "metrics_path": str(metrics_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Train XGBoost 1h-ahead stock close predictor.")
    parser.add_argument("--ticker", default="AAPL")
    parser.add_argument("--out-dir", default="ml/artifacts")
    parser.add_argument("--splits", type=int, default=4)
    parser.add_argument("--period", default="60d")
    args = parser.parse_args()

    result = walk_forward_train(ticker=args.ticker, n_splits=args.splits, period=args.period)
    paths = save_artifacts(result, args.out_dir)

    summary = {
        "saved": paths,
        "ticker": result["ticker"],
        "data_window": result["data_window"],
        "rows_downloaded": result["rows_downloaded"],
        "rows_trainable": result["rows_trainable"],
        "average": result["average"],
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
