"""CLI prediction using a saved model artifact (local).

This loads the trained model and predicts the 1-hour-ahead close from the latest
available 5-minute bars. It is for local/manual verification.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np

from .features import FEATURE_COLUMNS, HORIZON_BARS, build_features
from .ingest import download_ohlcv, get_ingest_metadata


def predict_next_hour(
    ticker: str = "AAPL",
    model_path: str = "ml/artifacts/model.joblib",
    period: str = "10d",
    interval: str = "5m",
) -> dict:
    model_path_p = Path(model_path)
    if not model_path_p.exists():
        raise FileNotFoundError(f"Model artifact not found: {model_path_p}")

    model = joblib.load(model_path_p)
    df = download_ohlcv(ticker=ticker, period=period, interval=interval)
    meta = get_ingest_metadata(df, ticker=ticker, period=period, interval=interval)
    feat = build_features(df, horizon_bars=HORIZON_BARS)
    if feat.empty:
        raise ValueError("Not enough data to build features for prediction.")

    feature_cols = list(getattr(model, "feature_columns", FEATURE_COLUMNS))
    feature_cols = [c for c in feature_cols if c in feat.columns]
    latest = feat[feature_cols].tail(1).astype(float)
    pred = float(np.asarray(model.predict(latest), dtype=float)[0])
    last_close = float(feat["close"].iloc[-1])

    return {
        "ticker": ticker.upper(),
        "model_path": str(model_path_p),
        "model_name": getattr(model, "model_name", model_path_p.stem),
        "data_window": meta,
        "last_close": round(last_close, 6),
        "predicted_close_1h": round(pred, 6),
        "delta": round(pred - last_close, 6),
        "delta_pct": round(((pred - last_close) / last_close) * 100, 6) if last_close else 0.0,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Predict 1-hour-ahead close using a saved model.")
    p.add_argument("--ticker", default="AAPL")
    p.add_argument("--model-path", default="ml/artifacts/model.joblib")
    p.add_argument("--period", default="10d")
    args = p.parse_args()
    print(json.dumps(predict_next_hour(args.ticker, args.model_path, period=args.period), indent=2))


if __name__ == "__main__":
    main()
