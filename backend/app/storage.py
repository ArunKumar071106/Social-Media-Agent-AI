"""Media files. Local disk for development, any S3-compatible service otherwise."""

from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config

from app.config import get_settings


class LocalStorage:
    def __init__(self) -> None:
        self.root = Path(get_settings().local_media_dir)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def delete(self, key: str) -> None:
        (self.root / key).unlink(missing_ok=True)


class S3Storage:
    def __init__(self) -> None:
        s = get_settings()
        self.bucket = s.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=s.s3_endpoint_url or None,
            aws_access_key_id=s.s3_access_key,
            aws_secret_access_key=s.s3_secret_key,
            region_name=s.s3_region,
            config=Config(s3={"addressing_style": "path"}),
        )

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


@lru_cache
def get_storage() -> LocalStorage | S3Storage:
    return S3Storage() if get_settings().storage == "s3" else LocalStorage()


def create_bucket() -> None:
    """For the local stack. In production, create the bucket yourself and keep it private."""
    storage = get_storage()
    if isinstance(storage, S3Storage):
        existing = [b["Name"] for b in storage.client.list_buckets()["Buckets"]]
        if storage.bucket not in existing:
            storage.client.create_bucket(Bucket=storage.bucket)
        print(f"Media bucket {storage.bucket} is ready")


if __name__ == "__main__":
    create_bucket()
