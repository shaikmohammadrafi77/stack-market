from __future__ import annotations

from app.core.config import Settings
from app.services.s3_service import S3Service


def _settings():
    return Settings(APP_ENV="test", DATABASE_URL="sqlite:///:memory:", S3_BUCKET="stockmarket01", AWS_REGION="ap-south-1")


def test_ping_success(monkeypatch) -> None:
    svc = S3Service(_settings())

    class FakeClient:
        def head_bucket(self, Bucket):
            assert Bucket == "stockmarket01"
            return {}

    svc._client = FakeClient()
    res = svc.ping()
    assert res["ok"] is True
    assert res["bucket"] == "stockmarket01"


def test_ping_failure(monkeypatch) -> None:
    svc = S3Service(_settings())

    class FakeClient:
        def head_bucket(self, Bucket):
            raise RuntimeError("boom")

    svc._client = FakeClient()
    # botocore exceptions are preferred, but generic exceptions should not escape? ping catches BotoCoreError/ClientError
    # so RuntimeError will propagate; adjust by using a ClientError-like type is harder. Instead test the handled path via ClientError.
    from botocore.exceptions import ClientError

    class FakeClient2:
        def head_bucket(self, Bucket):
            raise ClientError({"Error": {"Code": "403", "Message": "Forbidden"}}, "HeadBucket")

    svc._client = FakeClient2()
    res = svc.ping()
    assert res["ok"] is False
    assert "Forbidden" in (res["error"] or "")


def test_download_file(monkeypatch, tmp_path) -> None:
    svc = S3Service(_settings())
    calls = {}

    class FakeClient:
        def download_file(self, bucket, key, dest):
            calls["bucket"] = bucket
            calls["key"] = key
            calls["dest"] = dest

    svc._client = FakeClient()
    dest = tmp_path / "model.joblib"
    out = svc.download_file("models/stock-predictor/model.joblib", dest)
    assert out == dest
    assert calls["bucket"] == "stockmarket01"
    assert calls["key"] == "models/stock-predictor/model.joblib"


def test_upload_file(monkeypatch, tmp_path) -> None:
    svc = S3Service(_settings())
    calls = {}

    class FakeClient:
        def upload_file(self, src, bucket, key, ExtraArgs=None):
            calls["src"] = src
            calls["bucket"] = bucket
            calls["key"] = key
            calls["extra"] = ExtraArgs

    svc._client = FakeClient()
    src = tmp_path / "x.txt"
    src.write_text("hi", encoding="utf-8")
    uri = svc.upload_file(src, "models/x.txt", content_type="text/plain")
    assert uri == "s3://stockmarket01/models/x.txt"
    assert calls["extra"] == {"ContentType": "text/plain"}


def test_model_key() -> None:
    svc = S3Service(_settings())
    assert svc.model_key("model.joblib") == "models/stock-predictor/model.joblib"
