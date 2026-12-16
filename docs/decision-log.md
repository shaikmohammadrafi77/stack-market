# Decision Log

## 2026-03-10 - Start with a working vertical slice
- **Decision:** Implement backend + local compose + S3/RDS config first, keep ML/infra fully productionized incrementally.
- **Why:** Enables end-to-end development and AWS integration testing early (health checks, DB connectivity, S3 access, prediction path).
- **Tradeoff:** Initial prediction may use a naive fallback until a trained artifact is produced and wired.

## 2026-03-10 - AWS resources provided by user
- **S3 bucket:** `stockmarket01` (`arn:aws:s3:::stockmarket01`)
- **RDS cluster parameter group:** `clustergroup-d17ce8eb6d6b47f29c7beb6bda5e0c3b` (`arn:aws:rds:ap-south-1:288702974954:cluster-group:clustergroup-d17ce8eb6d6b47f29c7beb6bda5e0c3b`)
- **Region:** `ap-south-1`
- **Note:** Parameter group ARN is not a DB endpoint; app still needs actual RDS host/credentials.

## 2026-03-10 - Model baseline and honesty rule
- **Decision:** Keep naive baseline and require walk-forward comparison before claiming model usefulness.
- **Why:** Prevents overclaiming on noisy financial time series.
- **Tradeoff:** More work before "production-ready" model claims.
