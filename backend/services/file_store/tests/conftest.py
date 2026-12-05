import boto3
import pytest
from file_store.file_storage.s3 import S3Storage
from moto.server import ThreadedMotoServer
from wingman_wire.settings import StorageSettings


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
