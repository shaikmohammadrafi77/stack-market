# Architecture (Current Dev Slice)

## Current implemented flow
1. React frontend (Vite) calls backend API (`/api/predict`, `/api/health`).
2. FastAPI backend validates request and calls `PredictionService`.
3. `PredictionService` fetches recent 5-minute OHLCV data (yfinance), builds features, and:
   - loads a local/S3 model artifact if configured/available, else
   - falls back to a naive baseline prediction.
4. Backend returns prediction + recent prices + confidence band.
5. Backend best-effort stores prediction records in DB (SQLite local / RDS Postgres).
6. `/api/health/s3` checks bucket access for `stockmarket01`; `/api/health/db` checks DB connectivity.

## AWS integration (current)
- **S3**: model artifact storage/access (`S3_BUCKET`, `S3_MODEL_PREFIX`, `USE_S3_MODEL`)
- **RDS/Postgres**: SQLAlchemy via `DATABASE_URL` or `DB_*` env vars
- **Secrets**: to be wired via AWS Secrets Manager/SSM (currently env vars)

## Planned next (per README)
- Real training pipeline artifact versioning in S3
- Scheduled ingestion/retrain (EventBridge + ECS job/Lambda)
- Terraform provisioning for ECS/RDS/S3/IAM
- CloudWatch dashboards/alarms + drift monitoring
