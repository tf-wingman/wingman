"""Platform downloads reach the real File Store API before any attached message becomes ready."""

import hashlib
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import tomlkit
from file_store.app import create_app
from hangar.chat_adapter.inbox import next_ready, receive
from hangar.chat_adapter.transfer import Transfer
from hangar.chat_adapter.transport import TransportError
from hangar.task_delivery.files import AttachmentCache
from test_chat_inbox import accounts, incoming
from wingman_wire.client import ServiceClient
from wingman_wire.settings import Settings


class Requests(httpx.AsyncBaseTransport):
    def __init__(self, app):
        self.inner = httpx.ASGITransport(app)
        self.calls = []

    async def handle_async_request(self, request):
        self.calls.append((request.method, request.url.path))
        return await self.inner.handle_async_request(request)


@pytest.fixture
async def transfer_store(creation_job, administrator, tmp_path):
    job = creation_job
    settings, telegram, discord = await accounts(job, administrator)
    settings = settings.model_copy(update={"file_store_url": "https://files.test/api/v1"})
    file_settings = Settings(
        service="file_store",
        deployment_id=uuid4(),
        deployment_label="Chat files",
        database=job.settings.database,
        storage={"backend": "disk", "directory": tmp_path / "store"},
    )
    config = tmp_path / "files.toml"
    config.write_text(tomlkit.dumps(file_settings.model_dump(mode="json", exclude_none=True)))
    app = create_app(file_settings, config)
    async with app.router.lifespan_context(app):
        transport = Requests(app)
        cache = AttachmentCache(settings, directory=tmp_path / "cache", transport=transport)
        yield SimpleNamespace(
            job=job,
            administrator=administrator,
            settings=settings,
            telegram=telegram,
            discord=discord,
            app=app,
            transport=transport,
            cache=cache,
            worker=Transfer(job.database, settings, cache, transport=transport),
        )


async def test_retry_keeps_complete_originals_deduplicates_and_preserves_attachment_order(
    transfer_store,
):
    data = transfer_store
    content = b"The same immutable file attached under two names\x00"
    digest = hashlib.sha256(content).hexdigest()
    original = await receive(
        data.job.database,
        data.settings,
        incoming(
            data.telegram,
            files=[
                {"filename": "Original contract.pdf", "remote_id": "a"},
                {"filename": "Terms.pdf", "remote_id": "b"},
            ],
        ),
    )
    await receive(
        data.job.database,
        data.settings,
        incoming(data.discord, sender="owner_discord", text="Later message"),
    )

    class Source:
        def __init__(self):
            self.calls = []
            self.failure = True

        async def download(self, remote_id, path):
            self.calls.append(remote_id)
            if remote_id == "b" and self.failure:
                path.write_bytes(b"Partial bytes")
                raise TransportError("platform_file_unavailable", retryable=True)
            path.write_bytes(content)

    source = Source()
    await data.worker.process(original["id"], source)
    async with data.job.database.transaction() as connection:
        assert await next_ready(connection, data.administrator) is None
        row = await (
            await connection.execute(
                "SELECT state_id,error_code FROM hangar.inbound_delivery WHERE message_id=%s",
                (original["id"],),
            )
        ).fetchone()
        assert row == {"state_id": 1, "error_code": "platform_file_unavailable"}
        assert (
            await (
                await connection.execute(
                    "SELECT count(*) AS count FROM hangar.file_in_inbound_attachment",
                )
            ).fetchone()
        )["count"] == 1
    await data.worker.process(original["id"], source)
    assert source.calls == ["a", "b"]
    async with data.job.database.transaction() as connection:
        await connection.execute(
            "UPDATE hangar.inbound_delivery SET retry_at=NULL WHERE message_id=%s",
            (original["id"],),
        )
    source.failure = False
    await data.worker.process(original["id"], source)
    assert source.calls == ["a", "b", "b"]
    assert sum(method == "PUT" for method, _ in data.transport.calls) == 1
    async with data.job.database.transaction() as connection:
        ready = await next_ready(connection, data.administrator)
        assert ready["id"] == original["id"]
        assert ready["attachments"] == [
            {"hash": digest, "filename": "Original contract.pdf"},
            {"hash": digest, "filename": "Terms.pdf"},
        ]
        assert (
            await (
                await connection.execute("SELECT count(*) AS count FROM file_store.stored_file")
            ).fetchone()
        )["count"] == 1
    await data.app.state.catalog.reconcile_aliases()
    async with ServiceClient(
        data.settings.file_store_url, "file_store", transport=data.transport
    ) as peer:
        assert (await peer.http.get(f"files/{digest}/content")).content == content
        aliases = (await peer.http.get(f"files/{digest}/names")).json()["items"]
        assert [item["filename"] for item in aliases] == ["Original contract.pdf", "Terms.pdf"]


async def test_permanent_platform_failure_stays_pending_for_inspection_without_overtaking(
    transfer_store,
):
    data = transfer_store
    original = await receive(
        data.job.database,
        data.settings,
        incoming(
            data.telegram,
            files=[
                {"filename": "Original.pdf", "remote_id": "a"},
            ],
        ),
    )
    await receive(
        data.job.database,
        data.settings,
        incoming(data.discord, sender="owner_discord", text="Later message"),
    )

    class Removed:
        calls = 0

        async def download(self, remote_id, path):
            self.calls += 1
            raise TransportError("platform_file_unavailable")

    source = Removed()
    await data.worker.process(original["id"], source)
    await data.worker.process(original["id"], source)
    assert source.calls == 1 and data.transport.calls == []
    async with data.job.database.transaction() as connection:
        assert await next_ready(connection, data.administrator) is None
        row = await (
            await connection.execute(
                "SELECT state_id,error_code FROM hangar.inbound_delivery WHERE message_id=%s",
                (original["id"],),
            )
        ).fetchone()
        assert row == {"state_id": 4, "error_code": "platform_file_unavailable"}


async def test_rate_limited_download_waits_for_the_platform_delay(transfer_store):
    data = transfer_store
    original = await receive(
        data.job.database,
        data.settings,
        incoming(
            data.telegram,
            files=[
                {"filename": "Original.pdf", "remote_id": "a"},
            ],
        ),
    )

    class Limited:
        calls = 0

        async def download(self, remote_id, path):
            self.calls += 1
            raise TransportError("platform_rate_limited", retryable=True, retry_after=25)

    source = Limited()
    await data.worker.process(original["id"], source)
    await data.worker.process(original["id"], source)
    assert source.calls == 1
    async with data.job.database.transaction() as connection:
        delayed = await (
            await connection.execute(
                "SELECT extract(epoch FROM retry_at-last_attempt_at) AS delay "
                "FROM hangar.inbound_delivery WHERE message_id=%s",
                (original["id"],),
            )
        ).fetchone()
        assert delayed["delay"] >= 25
