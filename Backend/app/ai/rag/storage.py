"""Provider-neutral S3-compatible object storage adapter for uploaded documents.

The specific vendor (R2, B2, S3, Tigris, etc.) is intentionally deferred per
PLAN.md. Until OBJECT_STORAGE_BUCKET and credentials are configured, the default
adapter stays disabled and refuses writes cleanly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol


class ObjectStorageUnavailable(RuntimeError):
    """Raised when durable object storage is not configured."""


class ObjectStorage(Protocol):
    @property
    def enabled(self) -> bool: ...

    def put_bytes(self, key: str, data: bytes, *, content_type: str | None = None) -> str: ...

    def get_bytes(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...


class DisabledObjectStorage:
    """Safe default when no S3-compatible object store is configured."""

    @property
    def enabled(self) -> bool:
        return False

    def put_bytes(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        raise ObjectStorageUnavailable(
            "Durable object storage is not configured; document uploads are disabled."
        )

    def get_bytes(self, key: str) -> bytes:
        raise ObjectStorageUnavailable("Durable object storage is not configured.")

    def delete(self, key: str) -> None:
        return None


@dataclass(frozen=True)
class S3StorageConfig:
    endpoint_url: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    region: str = "auto"

    @classmethod
    def from_env(cls) -> "S3StorageConfig | None":
        bucket = os.getenv("OBJECT_STORAGE_BUCKET", "").strip()
        access_key = os.getenv("OBJECT_STORAGE_ACCESS_KEY_ID", "").strip()
        secret_key = os.getenv("OBJECT_STORAGE_SECRET_ACCESS_KEY", "").strip()
        endpoint = (
            os.getenv("OBJECT_STORAGE_ENDPOINT_URL")
            or os.getenv("OBJECT_STORAGE_ENDPOINT")
            or ""
        ).strip()
        region = os.getenv("OBJECT_STORAGE_REGION", "auto").strip() or "auto"
        if not (bucket and access_key and secret_key and endpoint):
            return None
        return cls(
            endpoint_url=endpoint,
            bucket=bucket,
            access_key_id=access_key,
            secret_access_key=secret_key,
            region=region,
        )


class S3CompatibleObjectStorage:
    """Thin S3-compatible adapter backed by boto3 when installed and configured."""

    def __init__(self, cfg: S3StorageConfig) -> None:
        self._cfg = cfg
        self._client = None

    @property
    def enabled(self) -> bool:
        return True

    def _get_client(self):
        if self._client is None:
            try:
                import boto3
            except ImportError as exc:
                raise ObjectStorageUnavailable(
                    "boto3 is required to use S3-compatible object storage."
                ) from exc
            self._client = boto3.client(
                "s3",
                endpoint_url=self._cfg.endpoint_url,
                aws_access_key_id=self._cfg.access_key_id,
                aws_secret_access_key=self._cfg.secret_access_key,
                region_name=self._cfg.region,
            )
        return self._client

    def put_bytes(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        extra = {"ContentType": content_type} if content_type else {}
        self._get_client().put_object(
            Bucket=self._cfg.bucket,
            Key=key,
            Body=data,
            **extra,
        )
        return key

    def get_bytes(self, key: str) -> bytes:
        resp = self._get_client().get_object(Bucket=self._cfg.bucket, Key=key)
        return resp["Body"].read()

    def delete(self, key: str) -> None:
        self._get_client().delete_object(Bucket=self._cfg.bucket, Key=key)


def get_object_storage() -> ObjectStorage:
    cfg = S3StorageConfig.from_env()
    if cfg is None:
        return DisabledObjectStorage()
    return S3CompatibleObjectStorage(cfg)
