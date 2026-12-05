"""S3 publication with conditional writes and bounded multipart buffers."""

import os
from typing import BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from wingman_wire.settings import StorageSettings

from file_store.file_storage.storage import StagedUpload, digest_file, validate_hash

S3_PART_SIZE = 8 * 1024 * 1024


class S3Storage:
    def __init__(self, settings: StorageSettings):
        if not settings.bucket:
            raise ValueError("S3 storage requires a bucket")
        credentials = {}
        if settings.access_key_env or settings.secret_key_env:
            if not settings.access_key_env or not settings.secret_key_env:
                raise ValueError("Configure both S3 credential environment references")
            credentials = {
                "aws_access_key_id": os.environ[settings.access_key_env],
                "aws_secret_access_key": os.environ[settings.secret_key_env],
            }
        self.bucket = settings.bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.endpoint,
            region_name=settings.region,
            config=Config(retries={"max_attempts": 3}, s3={"addressing_style": "path"}),
            **credentials,
        )
        self.client.head_bucket(Bucket=self.bucket)

    def locator(self, hash: str) -> str:
        validate_hash(hash)
        return f"objects/{hash[:2]}/{hash}"

    def publish(self, upload: StagedUpload, hash: str) -> bool:
        key = self.locator(hash)
        # The catalog holds a database lock for this hash during publication.
        try:
            with self.open(hash) as existing:
                if digest_file(existing) != hash:
                    raise OSError("Stored original failed its integrity check")
            return False
        except FileNotFoundError:
            pass
        multipart = None
        try:
            with upload.path.open("rb") as stream:
                if upload.bytes <= S3_PART_SIZE:
                    self.client.put_object(
                        Bucket=self.bucket,
                        Key=key,
                        Body=stream,
                        IfNoneMatch="*",
                        Metadata={"sha256": hash},
                    )
                else:
                    multipart = self.client.create_multipart_upload(
                        Bucket=self.bucket, Key=key, Metadata={"sha256": hash}
                    )["UploadId"]
                    parts = []
                    while chunk := stream.read(S3_PART_SIZE):
                        number = len(parts) + 1
                        result = self.client.upload_part(
                            Bucket=self.bucket,
                            Key=key,
                            UploadId=multipart,
                            PartNumber=number,
                            Body=chunk,
                        )
                        parts.append({"PartNumber": number, "ETag": result["ETag"]})
                    self.client.complete_multipart_upload(
                        Bucket=self.bucket,
                        Key=key,
                        UploadId=multipart,
                        MultipartUpload={"Parts": parts},
                        IfNoneMatch="*",
                    )
                    multipart = None
            return True
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
            with self.open(hash) as existing:
                if digest_file(existing) != hash:
                    raise OSError("Stored original failed its integrity check") from None
            return False
        finally:
            if multipart is not None:
                self.client.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=multipart)

    def open(self, hash: str) -> BinaryIO:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=self.locator(hash))["Body"]
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise FileNotFoundError(hash) from None
            raise

    def size(self, hash: str) -> int:
        try:
            return self.client.head_object(Bucket=self.bucket, Key=self.locator(hash))[
                "ContentLength"
            ]
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise FileNotFoundError(hash) from None
            raise
