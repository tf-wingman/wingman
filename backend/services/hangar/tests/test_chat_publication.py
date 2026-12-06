"""Agent chat output uses the real File Store before committing a durable send intent."""

import asyncio
import hashlib
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import tomlkit
from hangar.chat_adapter import api
from hangar.chat_adapter.inbox import receive
from hangar.chat_adapter.outgoing import Outgoing
from test_chat_inbox import incoming
from test_chat_outgoing import Sink
from test_chat_transfer import transfer_store as transfer_store
from wingman_wire.client import ServiceClient
from wingman_wire.http import create_service


@pytest.fixture
async def publishing(transfer_store, monkeypatch, tmp_path):
    data = transfer_store
    monkeypatch.setattr("hangar.chat_adapter.publication.AttachmentCache", lambda _: data.cache)
    config = tmp_path / "hangar.toml"
    config.write_text(tomlkit.dumps(data.settings.model_dump(mode="json", exclude_none=True)))
    app = create_service("hangar", data.settings, config, api.configure)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="https://hangar.test"
        ) as client,
    ):
        source = await receive(data.job.database, data.settings, incoming(data.telegram))
        sinks = {data.telegram: Sink(), data.discord: Sink()}
        yield SimpleNamespace(
            files=data,
            app=app,
            client=client,
            source=source["id"],
            sinks=sinks,
            outgoing=Outgoing(data.job.database, data.settings, data.cache, sinks),
        )


def body(data, **fields):
    return {
        "actor": {"kind": "agent", "id": str(data.files.administrator)},
        "instance_id": str(data.files.administrator),
        "source_message_id": str(data.source),
        "text": "Here is the completed review",
        "attachments": [],
        **fields,
    }


async def counts(data):
    async with data.files.job.database.transaction() as connection:
        return await (
            await connection.execute(
                "SELECT (SELECT count(*) FROM hangar.outgoing_message) AS messages,"
                "(SELECT count(*) FROM hangar.conversation_entry) AS entries,"
                "(SELECT count(*) FROM hangar.operation_receipt "
                "WHERE operation='publish_chat') AS receipts"
            )
        ).fetchone()


async def test_published_file_is_durable_exact_and_keeps_original_reply_route(publishing):
    data = publishing
    content = b"Reviewed immutable contract\n\x00"
    digest = hashlib.sha256(content).hexdigest()
    async with ServiceClient(
        data.files.settings.file_store_url, "file_store", transport=data.files.transport
    ) as peer:
        uploaded = await peer.http.put(f"files/{digest}/content", content=content)
        assert uploaded.status_code == 201, uploaded.text
    payload = body(data, attachments=[{"hash": digest, "filename": "Reviewed contract.pdf"}])
    response = await data.client.post(
        "/api/v1/chat/outbox", json=payload, headers={"Idempotency-Key": "review-output"}
    )
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["source_message_id"] == str(data.source)
    assert saved["attachments"] == [
        {"position": 0, "hash": digest, "filename": "Reviewed contract.pdf"}
    ]
    assert saved["state"] == "pending" and saved["selected_at"] is None
    assert (data.files.cache.directory / digest).read_bytes() == content
    await receive(
        data.files.job.database,
        data.files.settings,
        incoming(data.files.discord, sender="owner_discord", text="I am on Discord now"),
    )
    await data.outgoing.process(saved["id"])
    sink = data.sinks[data.files.telegram]
    assert len(sink.calls) == 2 and sink.calls[1][1] == "Reviewed contract.pdf"
    assert sink.calls[1][3] == content and not data.sinks[data.files.discord].calls
    delivered = (await data.client.get(f"/api/v1/chat/outbox/{saved['id']}")).json()
    assert delivered["state"] == "delivered"
    assert [part["kind"] for part in delivered["parts"]] == ["text", "file"]
    assert delivered["parts"][1]["hash"] == digest
    # Replay is the accepted representation, even after delivery; it cannot enqueue again.
    replay = await data.client.post(
        "/api/v1/chat/outbox", json=payload, headers={"Idempotency-Key": "review-output"}
    )
    assert replay.status_code == 201 and replay.json() == saved
    assert await counts(data) == {"messages": 1, "entries": 1, "receipts": 1}
    await data.files.app.state.catalog.reconcile_aliases()
    async with ServiceClient(
        data.files.settings.file_store_url, "file_store", transport=data.files.transport
    ) as peer:
        names = (await peer.http.get(f"files/{digest}/names")).json()["items"]
    assert names[0]["filename"] == "Reviewed contract.pdf"


async def test_unavailable_attachment_and_bad_source_do_not_publish_partial_output(publishing):
    data = publishing
    payload = body(data, attachments=[{"hash": "a" * 64, "filename": "Missing.pdf"}])
    response = await data.client.post(
        "/api/v1/chat/outbox", json=payload, headers={"Idempotency-Key": "unavailable"}
    )
    assert response.status_code == 503 and response.json()["code"] == "attachment_unavailable"
    assert await counts(data) == {"messages": 0, "entries": 0, "receipts": 0}
    for changes, expected in (
        ({"source_message_id": str(uuid4())}, 409),
        ({"actor": {"kind": "commander"}}, 422),
        ({"actor": {"kind": "agent", "id": str(uuid4())}}, 422),
        ({"text": ""}, 422),
        (
            {
                "instance_id": str(data.files.job.instance_id),
                "actor": {"kind": "agent", "id": str(data.files.job.instance_id)},
            },
            409,
        ),
    ):
        invalid = await data.client.post(
            "/api/v1/chat/outbox",
            json=body(data, **changes),
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert invalid.status_code == expected, invalid.text
    assert await counts(data) == {"messages": 0, "entries": 0, "receipts": 0}


async def test_concurrent_output_replays_one_intent_and_changed_content_conflicts(publishing):
    data = publishing
    payload = body(data, text="Which accounting period?", kind="question")
    replies = await asyncio.gather(
        *[
            data.client.post(
                "/api/v1/chat/outbox", json=payload, headers={"Idempotency-Key": "question"}
            )
            for _ in range(8)
        ]
    )
    assert all(reply.status_code == 201 for reply in replies)
    assert all(reply.json() == replies[0].json() for reply in replies)
    conflict = await data.client.post(
        "/api/v1/chat/outbox",
        json=payload | {"text": "Different question"},
        headers={"Idempotency-Key": "question"},
    )
    assert conflict.status_code == 409 and conflict.json()["code"] == "idempotency_conflict"
    assert await counts(data) == {"messages": 1, "entries": 1, "receipts": 1}
    async with data.files.job.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT k.code,e.actor_agent_id FROM hangar.conversation_entry e "
                "JOIN hangar.conversation_entry_kind k ON k.id=e.kind_id"
            )
        ).fetchone()
    assert row == {"code": "question", "actor_agent_id": data.files.administrator}
