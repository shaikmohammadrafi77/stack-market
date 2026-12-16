# Stock Predictor (End-to-End 3-Tier ML Application)

> **Disclaimer (Educational Project Only):** This project is for educational and research purposes only. It is **not financial advice**. Stock price prediction is uncertain, and past performance does **not** guarantee future results.

## Project status (updated)
This repo started as a scaffold. A **minimal working backend vertical slice** is now implemented so development can start with **AWS S3 + RDS (PostgreSQL)** configuration:

- FastAPI backend with:
  - `GET /api/health`
  - `GET /api/health/db` (DB connectivity check)
  - `GET /api/health/s3` (S3 bucket access check)
  - `GET /api/predict?ticker=AAPL` (1-hour-ahead naive/model-backed prediction response)
- SQLAlchemy DB wiring (SQLite local fallback, PostgreSQL/RDS via env vars)
- S3 service wrapper for model artifact access (`stockmarket01`)
- Docker Compose for local `db + backend + frontend` startup
- `.env.example` with your provided AWS resource identifiers

## Your AWS resources (provided)
- **S3 bucket:** `stockmarket01`  
  - ARN: `arn:aws:s3:::stockmarket01`
- **RDS cluster parameter group:** `clustergroup-d17ce8eb6d6b47f29c7beb6bda5e0c3b`  
  - ARN: `arn:aws:rds:ap-south-1:288702974954:cluster-group:clustergroup-d17ce8eb6d6b47f29c7beb6bda5e0c3b`
- **Region:** `ap-south-1`

> Important: the parameter group ARN is useful, but the app still needs the actual **RDS endpoint + credentials** to connect.

## Quick start (local)

### 1. Create env file
```powershell
Copy-Item .env.example .env
```

Edit `.env` as needed:
- keep SQLite for local quick start, or
- set `DATABASE_URL` to your RDS PostgreSQL endpoint

### 2. Run with Docker Compose
```powershell
docker compose --env-file .env up --build
```

Services:
- Backend: `http://localhost:8000` (docs at `/docs`)
- Frontend: `http://localhost:3000` (scaffold UI container)
- Postgres (local dev): `localhost:5432`

### 3. Test backend endpoints
- `GET http://localhost:8000/health` (liveness)
- `GET http://localhost:8000/api/health` (service/config status)
- `GET http://localhost:8000/api/health/db` (DB connectivity)
- `GET http://localhost:8000/api/health/s3` (S3 access check)
- `GET http://localhost:8000/api/predict?ticker=AAPL` (**development-only** until a production data source exists). Outside `APP_ENV=development` it returns **HTTP 503** with `Predictions are development-only: no production data source is configured.` Response includes `model_source`, `data_source`, `data_source_note`, and `validated` (always `false` in this milestone). **The response model is not validated on unseen data** (the served artifact is trained on all labeled rows for demo). **No confidence interval is returned** because the interval method was not validated. The Yahoo chart fallback is development-only and never used outside development.
- `GET http://localhost:8000/api/history?ticker=AAPL&limit=20` (prediction history; alias: `/api/predictions/history`)
- `GET http://localhost:8000/api/model-metrics` (saved ML metrics artifact status/content)
- `GET http://localhost:8000/metrics` (Prometheus-compatible metrics)

## AWS S3 + RDS configuration

### S3
The backend is preconfigured to use:
- `S3_BUCKET=stockmarket01`
- `S3_MODEL_PREFIX=models/stock-predictor`

Set `USE_S3_MODEL=true` to make the prediction service attempt downloading `model.joblib` from S3.

### RDS (PostgreSQL)
Use either:
- `DATABASE_URL=postgresql+psycopg2://<user>:<password>@<rds-endpoint>:5432/<db>?sslmode=require`
or the `DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD` variables in `.env`.

See `docs/aws-setup.md` for setup details and IAM notes.

## What is implemented now vs. scaffolded
### Implemented
- Backend API skeleton + prediction endpoint (working baseline)
- DB connectivity + prediction record persistence (best-effort)
- S3 connectivity check/service wrapper
- Docker compose for local dev
- Env/config templates

### Still scaffold / next to implement
- Full ML training pipeline (ingest/features/train/evaluate/backtest) producing real model artifacts
- Frontend UI wiring to backend endpoints
- Terraform modules (S3/RDS/ECS/IAM/Scheduler) and real AWS deployment
- CI/CD build/push/deploy jobs
- Tests/coverage and monitoring dashboards

## Repo structure
(See tree in this folder; scaffolded components remain for incremental implementation.)

## Safety / disclaimer
This application is for educational/research use only. It is **not financial advice**.





## Measured API latency (local/dev measurement)
- Measured on 2026-12-15 in this environment via real /api/predict?ticker=AAPL (no injected bars), with yfinance failure present and fallback allowed in development.
- Cold call (cache cleared): 13.367s. Warm call (cached bars, 5-min TTL): 0.052s.
- Cold latency is dominated by yfinance failure/timeout handling plus fallback fetch in this environment.


