from __future__ import annotations

import logging
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings

logger = logging.getLogger(__name__)


class S3Service:
    """Small wrapper around S3 for model artifacts and data snapshots."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.bucket = settings.s3_bucket
        self.region = settings.aws_region
        self._client = None

    @property
    def client(self):
        if self._client is None:
            self._client = boto3.client("s3", region_name=self.region)
        return self._client

    def ping(self) -> dict:
        """Check bucket access (HeadBucket). Returns status info; does not raise for common errors."""
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return {"ok": True, "bucket": self.bucket, "region": self.region}
        except (ClientError, BotoCoreError) as e:
            logger.warning("S3 head_bucket failed for %s: %s", self.bucket, e)
            return {"ok": False, "bucket": self.bucket, "region": self.region, "error": str(e)}

    def download_file(self, key: str, dest_path: str | Path) -> Path:
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.bucket, key, str(dest))
        logger.info("Downloaded S3 object", extra={"bucket": self.bucket, "key": key})
        return dest

    def upload_file(self, src_path: str | Path, key: str, content_type: str | None = None) -> str:
        src = Path(src_path)
        extra = {"ContentType": content_type} if content_type else None
        if extra:
            self.client.upload_file(str(src), self.bucket, key, ExtraArgs=extra)
        else:
            self.client.upload_file(str(src), self.bucket, key)
        uri = f"s3://{self.bucket}/{key}"
        logger.info("Uploaded file to S3", extra={"bucket": self.bucket, "key": key})
        return uri

    def model_key(self, filename: str = "model.joblib") -> str:
        return f"{self.settings.s3_model_prefix.rstrip('/')}/{filename}"
