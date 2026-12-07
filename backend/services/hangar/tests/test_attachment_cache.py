"""Incomplete, corrupt and locally modified bytes never become accepted attachment input."""

import asyncio
import hashlib
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from hangar.task_delivery.files import AttachmentCache
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment


def store(tmp_path, handler):
    settings = SimpleNamespace(
        file_store_url="https://files.test/prefix/api/v1",
        allow_insecure_http=False,
        tls=SimpleNamespace(ca_file=None),
    )
    requests = []

    def route(request):
        requests.append(request)
        if request.url.path.endswith("/meta"):
            return httpx.Response(
                200,
                json={
                    "service": "file_store",
                    "api_major": 1,
                    "deployment": {"id": str(uuid4()), "label": "Files"},
                    "server_time": datetime.now(UTC).isoformat(),
                    "capabilities": ["file_download"],
                    "public_web_bases": {},
                },
            )
        return handler(request)

    return AttachmentCache(
        settings, directory=tmp_path, transport=httpx.MockTransport(route)
    ), requests


async def test_cache_verifies_repairs_and_preserves_names_without_redundant_downloads(tmp_path):
    data = b"Signed ledger\n" * 15000
    digest = hashlib.sha256(data).hexdigest()
    cache, requests = store(tmp_path, lambda request: httpx.Response(200, content=data))
    aliases = [Attachment(hash=digest, filename=name) for name in ("ledger.txt", "../signed.txt")]
    manifest = await cache.materialize(aliases)
    assert [item["filename"] for item in manifest] == ["ledger.txt", "../signed.txt"]
    assert [item["path"] for item in manifest] == [str(tmp_path / digest)] * 2
    assert (tmp_path / digest).read_bytes() == data
    assert len(requests) == 2
    assert await cache.materialize(aliases) == manifest
    assert len(requests) == 2
    # The coding tool can modify its local filesystem. Recheck before another invocation.
    (tmp_path / digest).chmod(0o600)
    (tmp_path / digest).write_bytes(b"Wrong local bytes")
    assert await cache.materialize(aliases) == manifest
    assert len(requests) == 4 and (tmp_path / digest).read_bytes() == data
    (tmp_path / digest).unlink()
    assert await cache.materialize(aliases) == manifest
    assert len(requests) == 6
    assert not list(tmp_path.glob(".download-*"))


@pytest.mark.parametrize("failure", ["corrupt", "short", "missing", "timeout"])
async def test_failed_download_does_not_publish_or_leave_a_partial_file(tmp_path, failure):
    data = b"Complete content"
    digest = hashlib.sha256(data).hexdigest()

    def response(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("File Store unavailable", request=request)
        if failure == "missing":
            return httpx.Response(404)
        if failure == "short":
            return httpx.Response(200, content=data, headers={"content-length": str(len(data) + 1)})
        return httpx.Response(200, content=b"Different content")

    cache, _ = store(tmp_path, response)
    with pytest.raises(ApiError) as error:
        await cache.materialize([Attachment(hash=digest, filename="ledger.txt")])
    assert error.value.status == 503 and error.value.body.retryable
    assert not (tmp_path / digest).exists()
    assert not list(tmp_path.glob(".download-*"))


async def test_concurrent_downloads_publish_only_the_same_complete_content(tmp_path):
    data = b"Byte identical across callers\n" * 5000
    digest = hashlib.sha256(data).hexdigest()
    cache, _ = store(tmp_path, lambda request: httpx.Response(200, content=data))
    attachment = Attachment(hash=digest, filename="ledger.txt")
    results = await asyncio.gather(*(cache.materialize([attachment]) for _ in range(8)))
    assert all(result == results[0] for result in results)
    assert (tmp_path / digest).read_bytes() == data
    assert not list(tmp_path.glob(".download-*"))
