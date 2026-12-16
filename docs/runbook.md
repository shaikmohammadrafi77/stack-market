# Runbook (Stock Predictor)

## Local dev (Docker)
1. `Copy-Item .env.example .env`
2. `docker compose --env-file .env up --build db backend`
3. Open `http://localhost:8000/docs`

## Local dev (no Docker, backend only)
1. `python -m venv .venv`
2. `.\.venv\Scripts\Activate.ps1`
3. `pip install -r backend/requirements.txt`
4. `uvicorn app.main:app --reload --host 0.0.0.0 --port 8000` (run from `backend/`)

## Health checks
- `GET /api/health` - app config/status
- `GET /api/health/db` - DB connectivity (`SELECT 1`)
- `GET /api/health/s3` - S3 bucket access check
- `GET /health` - simple liveness alias
- `GET /metrics` - Prometheus-style placeholder metrics

## ML training (local)
From repo root (after installing `ml/requirements.txt`):
- `python -m ml.src.train --ticker AAPL --out-dir ml/artifacts`
- `python -m ml.src.evaluate --model-path ml/artifacts/model.joblib --ticker AAPL`
- `python -m ml.src.backtest --model-path ml/artifacts/model.joblib --ticker AAPL`

Or use:
- `./scripts/train_model.ps1 -Ticker AAPL`

## AWS S3 / RDS notes
- S3 bucket configured by env: `S3_BUCKET` (default `stockmarket01`)
- RDS connection configured by `DATABASE_URL` or `DB_HOST/DB_USER/DB_PASSWORD/...`
- The provided RDS *cluster parameter group* ARN is not a DB endpoint; a real endpoint is required.

## Common issues
- **`/api/health/s3` fails**: AWS credentials missing/invalid, bucket permissions, or wrong region.
- **`/api/health/db` fails**: bad endpoint/creds/SG/network/SSL settings.
- **`/api/predict` fails**: ticker unavailable or yfinance/data fetch issue.
- **Frontend can't reach backend**: check `VITE_API_BASE_URL` and CORS (`CORS_ORIGINS`).

## Rollback (planned / production)
- ECS: deploy previous task definition revision
- Model: set `USE_S3_MODEL=true` and point `S3_MODEL_PREFIX` to previous artifact version (versioning recommended)
- DB: use migrations and backups/snapshots before schema changes
