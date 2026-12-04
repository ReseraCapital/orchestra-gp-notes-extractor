"""AWS S3 (and S3-compatible stores such as MinIO or Cloudflare R2 via endpoint_url).

    storage:
      type: s3
      prefix: gp-notes
      s3:
        bucket: my-bucket
        region: us-east-1
        endpoint_url: ""          # only for S3-compatible stores

Credentials come from AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY in .env, or the
standard AWS chain (profile, SSO, instance / task role).

Install: pip install -e ".[s3]"
"""

from __future__ import annotations

from pathlib import Path

from gp_notes.storage.base import ObjectStore


class S3Store(ObjectStore):
    name = "s3"

    def __init__(self, bucket: str, region: str | None = None, endpoint_url: str | None = None):
        try:
            import boto3
        except ImportError as e:
            raise RuntimeError('S3 storage needs: pip install -e ".[s3]"') from e
        if not bucket:
            raise ValueError("storage.s3.bucket is required")
        self.bucket = bucket
        self.client = boto3.client("s3", region_name=region or None, endpoint_url=endpoint_url or None)

    def upload(self, local: Path, key: str) -> None:
        self.client.upload_file(str(local), self.bucket, key)

    def download(self, key: str, local: Path) -> bool:
        if self.size(key) is None:
            return False
        local.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.with_name(local.name + ".part")
        self.client.download_file(self.bucket, key, str(tmp))
        tmp.replace(local)
        return True

    def exists(self, key: str) -> bool:
        return self.size(key) is not None

    def size(self, key: str) -> int | None:
        from botocore.exceptions import ClientError
        try:
            return self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(obj["Key"] for obj in page.get("Contents", []))
        return keys

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def describe(self) -> str:
        return f"s3://{self.bucket}"
