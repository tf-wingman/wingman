import hashlib
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import boto3
import pytest
from file_store.file_storage.catalog import Catalog
from file_store.file_storage.s3 import S3Storage
from file_store.file_storage.storage import StagedUpload, stage_upload
from moto.server import ThreadedMotoServer
from wingman_wire.database import Database
from wingman_wire.settings import Settings, StorageSettings


@pytest.fixture
def s3(monkeypatch):
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    host, port = server.get_host_and_port()
    endpoint = f"http://{host}:{port}"
    monkeypatch.setenv("WINGMAN_S3_TEST_ACCESS", "testing")
    monkeypatch.setenv("WINGMAN_S3_TEST_SECRET", "testing")
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )
    client.create_bucket(Bucket="wingman-test")
    try:
        yield S3Storage(
            StorageSettings(
                backend="s3",
                bucket="wingman-test",
                endpoint=endpoint,
                access_key_env="WINGMAN_S3_TEST_ACCESS",
                secret_key_env="WINGMAN_S3_TEST_SECRET",
            )
        )
    finally:
        server.stop()


@pytest.mark.parametrize("size", [3, 9 * 1024 * 1024])
def test_conditional_s3_publication_over_http(s3, tmp_path, size):
    value = (b"abcdefgh" * ((size + 7) // 8))[:size]
    hash = hashlib.sha256(value).hexdigest()
    path = tmp_path / "verified-upload"
    path.write_bytes(value)
    upload = StagedUpload(path, size, value[:4096])
    if size == 3:
        with ThreadPoolExecutor(max_workers=2) as workers:
            outcomes = list(workers.map(lambda _: s3.publish(upload, hash), range(2)))
    else:
        outcomes = [s3.publish(upload, hash), s3.publish(upload, hash)]
    assert sorted(outcomes) == [False, True]
    assert s3.size(hash) == size
    with s3.open(hash) as stream:
        assert stream.read() == value
    assert not s3.client.list_multipart_uploads(Bucket=s3.bucket).get("Uploads")


def test_failed_multipart_is_aborted(s3, tmp_path, monkeypatch):
    value = b"x" * (9 * 1024 * 1024)
    path = tmp_path / "verified-upload"
    path.write_bytes(value)
    hash = hashlib.sha256(value).hexdigest()

    def unavailable(**arguments):
        raise ConnectionError("Injected failure during multipart upload")

    monkeypatch.setattr(s3.client, "upload_part", unavailable)
    with pytest.raises(ConnectionError):
        s3.publish(StagedUpload(path, len(value), value[:4096]), hash)
    assert not s3.client.list_multipart_uploads(Bucket=s3.bucket).get("Uploads")
    with pytest.raises(FileNotFoundError):
        s3.open(hash)


async def test_concurrent_multipart_publications_share_one_catalog_record(
    database,
    s3,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("WINGMAN_S3_CATALOG_DSN", database)
    db = Database(
        Settings(
            service="file_store",
            deployment_id=uuid4(),
            deployment_label="S3",
            database={"dsn_env": "WINGMAN_S3_CATALOG_DSN"},
        )
    )
    await db.open()
    catalog = Catalog(db, s3)
    value = b"x" * (9 * 1024 * 1024)
    hash = hashlib.sha256(value).hexdigest()

    async def publish():
        async def chunks():
            yield value

        staged = await stage_upload(chunks(), tmp_path, hash, len(value))
        try:
            return await catalog.publish(staged, hash, None)
        finally:
            staged.path.unlink()

    try:
        import asyncio

        results = await asyncio.gather(publish(), publish())
        assert sorted(status for status, body in results) == [200, 201]
        with s3.open(hash) as stream:
            assert stream.read() == value
    finally:
        await db.pool.close()
