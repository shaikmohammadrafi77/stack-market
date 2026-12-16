# AWS Setup (S3 + RDS) - Stock Predictor

This project is configured to use the AWS resources you provided:

- **S3 bucket (model/data artifacts):** `stockmarket01`
  - ARN: `arn:aws:s3:::stockmarket01`
- **RDS cluster parameter group (provided):** `clustergroup-d17ce8eb6d6b47f29c7beb6bda5e0c3b`
  - ARN: `arn:aws:rds:ap-south-1:288702974954:cluster-group:clustergroup-d17ce8eb6d6b47f29c7beb6bda5e0c3b`
- **Region:** `ap-south-1`

> Note: An RDS *cluster parameter group* ARN is not the same as a database endpoint.  
> To connect the app to RDS you still need the **RDS endpoint/host, port, db name, username, password**.

## 1) Local configuration

1. Copy `.env.example` to `.env`
2. Set AWS and DB values:

```env
AWS_REGION=ap-south-1
S3_BUCKET=stockmarket01
S3_MODEL_PREFIX=models/stock-predictor
USE_S3_MODEL=false

# For local dev (default)
DATABASE_URL=sqlite:///./stock_predictor.db

# For AWS RDS PostgreSQL (example)
# DATABASE_URL=postgresql+psycopg2://<user>:<password>@<rds-endpoint>:5432/stock_predictor
# DB_SSLMODE=require
```

## 2) S3 usage in this project

The backend includes an S3 service wrapper (`backend/app/services/s3_service.py`) that can:
- check bucket access (`HEAD /` style via SDK) using `GET /api/health/s3`
- download/upload model artifacts (used by prediction service when `USE_S3_MODEL=true`)

### Expected S3 layout (suggested)
- `s3://stockmarket01/models/stock-predictor/model.joblib`
- `s3://stockmarket01/datasets/...` (optional)
- `s3://stockmarket01/metrics/...` (optional)

## 3) RDS usage in this project

The backend uses SQLAlchemy and reads `DATABASE_URL` (or `DB_HOST/DB_USER/DB_PASSWORD/...`).

- On startup, it attempts to create tables automatically (dev convenience).
- `GET /api/health/db` verifies DB connectivity (`SELECT 1`).
- Predictions are stored in `prediction_records` (best-effort insert).

### RDS connectivity checklist
- RDS security group allows inbound from your app (ECS task SG / your IP for local testing)
- DB is in reachable subnets (public for quick local test, or private with VPN/bastion)
- Correct creds/SSL settings (`DB_SSLMODE=require` is common)

## 4) IAM permissions (minimum for S3 model access)

For the backend task/role to read model artifacts from `stockmarket01`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": "arn:aws:s3:::stockmarket01"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": "arn:aws:s3:::stockmarket01/*"
    }
  ]
}
```

Tighten `PutObject`/prefixes in production.

## 5) What I still need from you to fully wire RDS

Provide (or set in `.env` / Secrets Manager) the actual RDS connection details:
- RDS endpoint (host)
- Port (usually 5432)
- Database name
- Username
- Password
- Whether SSL is required (usually yes)

If you want, I can also wire Terraform to **create/manage** the RDS instance/cluster and output the endpoint automatically (but that requires confirming whether you want a new DB or to connect to an existing one).