# Model Report (AAPL, 5-minute bars, 1-hour horizon)

> **Educational project only. Not financial advice.**  
> This report is based on real Yahoo Finance data runs (no synthetic/fake metrics). Stock prediction is uncertain and can fail badly in regime shifts.

## Production status (important)
- **The API is development-only until a production data source exists.** Outside APP_ENV=development, /api/predict returns **HTTP 503** (Predictions are development-only: no production data source is configured.) and does not use the Yahoo fallback.
- **Model status (honest):** the XGBoost model **does NOT beat the naive last-close baseline on primary walk-forward metrics** (MAE/RMSE/MAPE). It should not be presented as a production-grade predictor.

## Run summary (real data)
- **Run (local):** 2026-12-15 (commands executed in this workspace)
- **Ticker:** AAPL
- **Interval:** 5-minute bars
- **Horizon:** 1 hour ahead = **12 bars** (12 x 5 minutes)
- **Actual data window (UTC):** **2026-09-21T13:30:00+00:00** to **2026-12-14T21:00:00+00:00** (**84.3125 days** span)
- **Rows downloaded (5-min bars):** **4627**
- **Rows trainable (with 1h-ahead target):** **4578**
- **Data source (all runs):** `yahoo_chart_api_fallback` (real Yahoo Finance chart endpoint). **yfinance failed in this environment** (`JSONDecodeError` / no data), so the shared ingest used the Yahoo chart API fallback (same real market data source). **This fallback is development-only.** No synthetic data was generated.

## Model / baseline
- **Baseline (required):** naive last-close (`predict 1h-ahead close = last observed close`)
- **Model family:** `xgboost-1h-close-v1` (XGBoost regressor)
- **Features (past-only):** returns (1/3/12), SMA/EMA (12/36), RSI(14), MACD(12/26/9), volume change/rolling mean, high-low range %
- **Leakage controls:** time-ordered splits only, no shuffling, target is `close.shift(-12)` only

## Which model is served vs which model was evaluated (important)
- **API-served model (`ml/artifacts/model.joblib`, `model_source=trained_artifact` when loaded):** trained on **all labeled rows** after walk-forward selection (for demo/deployment artifact). **This served all-data model was NOT validated on unseen data.**
- **Evaluation/backtest model:** a **fresh leakage-free model trained on the first 80% only** and evaluated/backtested on the **last 20% holdout only**. This is the model used for the holdout evaluation and holdout backtest results below. The saved all-data artifact is **not** used for backtest decisions.

## Primary verdict (based on walk-forward validation)
Command (real run): `python -m ml.src.train --ticker AAPL --out-dir ml/artifacts`

Walk-forward setup (exact): expanding-window, time-ordered, **4 folds** on **4578** trainable rows.
- Fold 1: train 915 / test 915
- Fold 2: train 1830 / test 915
- Fold 3: train 2745 / test 915
- Fold 4: train 3660 / test 918

| Metric (walk-forward average) | XGBoost model | Naive baseline (last close) | Better? |
|---|---:|---:|---|
| MAE | 2.2985 | 1.3305 | **Baseline** |
| RMSE | 3.0649 | 2.1060 | **Baseline** |
| MAPE | 0.6613% | 0.3840% | **Baseline** |
| Directional accuracy | 51.38% | n/a | n/a |

**Primary verdict (basis = walk-forward averages above):** The model **does NOT beat** the naive last-close baseline on MAE/RMSE/MAPE. It should **not** be claimed as better than baseline for 1-hour price prediction on this run.

## Secondary check (time-ordered holdout, leakage-free)
Command (real run): `python -m ml.src.evaluate --model-path ml/artifacts/model.joblib --ticker AAPL`

Exact split used: **time-ordered holdout** on the same 4578 trainable rows, **first 80% train (3662 rows) / last 20% test (916 rows)**, no shuffle.  
To avoid holdout leakage, evaluation trains a **fresh model on the first 80% only** and evaluates on the last 20% (the saved artifact is for deployment/demo and was fit on all labeled rows after walk-forward).

| Metric (holdout, secondary) | XGBoost model (fresh train80/test20) | Naive baseline (last close) | Better? |
|---|---:|---:|---|
| MAE | 1.3641 | 1.1937 | **Baseline** |
| RMSE | 1.8908 | 1.7237 | **Baseline** |
| MAPE | 0.3925% | 0.3434% | **Baseline** |
| Directional accuracy | 49.67% | n/a | n/a |

**Secondary verdict:** This leakage-free holdout also does **not** beat the naive baseline on MAE/RMSE/MAPE (consistent with the walk-forward verdict).

## Simple backtest (holdout-only, leakage-free, non-overlapping trades)
Command (real run): `python -m ml.src.backtest --ticker AAPL --cost-bps 5`

Backtest setup (exact):
- **Model used for backtest:** fresh `xgboost-1h-close-v1` trained on **first 80% only** (leakage-free). **`ml/artifacts/model.joblib` (all-data model) was NOT used.**
- Holdout slice: last 20% of trainable rows (**916 rows**) — **holdout-only**.
- **Non-overlapping** 1h trades only: enter every **12 bars**, hold **12 bars** (no overlapping positions/returns compounded)
- **Number of trades:** **77** (holdout-only)
- **Transaction costs:** **5 bps per turnover** (applied on position changes; buy-and-hold pays one entry cost)

Per-trade returns are recorded in the backtest JSON output (77 trades; each includes entry/exit, signal, market return, strategy return after cost, and cost). Summary:

| Strategy (holdout-only, 77 trades) | Total return % (compounded over non-overlapping trades) | Max drawdown % | Total costs % | Beats buy-and-hold? |
|---|---:|---:|---:|---|
| Model long/flat (non-overlapping, leakage-free holdout model) | 4.1353% | -0.9183% | 1.55% | **Yes** (on this slice) |
| Buy-and-hold (same non-overlapping 1h intervals, 1 entry) | -6.7677% | -7.2686% | 0.05% | n/a |

**Backtest note (honest):** This is a simplified educational backtest (holdout-only, non-overlapping, leakage-free model, but still idealized; no slippage/spread model beyond bps turnover cost). Even though it beats buy-and-hold on this slice, the **primary walk-forward error metrics do not beat the naive baseline**, so this does **not** justify a claim of reliable predictive edge. The served all-data API model was not validated on unseen data.

## Directional accuracy baseline note
- **Baseline directional accuracy is reported as `n/a`** because the naive last-close baseline predicts no price change (zero direction), which is not a meaningful directional classifier baseline.

## Confidence range note (API)
- The backend `/api/predict` response **does not include a confidence range**. The previous heuristic range was not statistically justified/calibrated for this model and was removed.

## Limitations / next steps
- Data access was flaky in this environment (`yfinance` failed); fallback used real Yahoo chart API (**development-only fallback**).
- Single ticker and one historical window only.
- No tuning performed to improve scores after seeing results.
- Next steps: test multiple tickers/windows, calibrate uncertainty properly if a range is needed, and require consistent walk-forward improvement over baseline before stronger claims.

## Measured API latency (this environment)
- Measured on 2026-12-15 via real /api/predict?ticker=AAPL path (no injected bars), with yfinance failure present and Yahoo chart fallback allowed in development.
- Cold call (cache cleared): **13.367s** (model_source=trained_artifact, data_source=yahoo_chart_api_fallback).
- Warm call (cached bars, 5-minute TTL): **0.052s** (model_source=trained_artifact, data_source=yahoo_chart_api_fallback).
- Note: cold latency is dominated by yfinance failure/timeout handling plus fallback fetch in this environment.


