"""Original DM admission preserves cross-platform order, full attachments and reply routing."""

import asyncio
import hashlib
from uuid import uuid4

import httpx
import psycopg
import pytest
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_harness.turn import CommanderText, accept_commander_text
from hangar.agent_registry.removal_blockers import local_blockers
from hangar.chat_adapter.inbox import (
    Incoming,
    bind_account,
    destination,
    next_ready,
    receive,
    store_attachment,
)
from hangar.conversation.views import WindowQuery
from hangar.conversation.window import window
from test_attachment_cache import store
from test_harness_runtime import Runtime
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment


async def accounts(job, administrator):
    settings = job.settings.model_copy(
        update={
            "commander_handles": {"telegram": "owner_telegram", "discord": "owner_discord"},
        }
    )
    telegram = await bind_account(job.database, settings, administrator, "telegram", "tg-bot")
    discord = await bind_account(job.database, settings, administrator, "discord", "discord-bot")
    return settings, telegram, discord


def incoming(
    account_id, *, message_id="1", sender="owner_telegram", text="Original text", files=()
):
    return Incoming(
        account_id=account_id,
        message_id=message_id,
        dm_id=f"dm-{account_id}",
        sender_handle=sender,
        text=text,
        attachments=list(files),
    )


async def test_delayed_attached_dm_holds_later_discord_input_and_preserves_reply_route(
    creation_job,
    administrator,
    tmp_path,
):
    job = creation_job
    settings, telegram, discord = await accounts(job, administrator)
    message = incoming(
        telegram,
        text="Review this contract",
        files=[
            {"filename": "contract.pdf", "remote_id": "document-1"},
            {"filename": "terms.pdf", "remote_id": "document-2"},
        ],
    )
    original = await receive(job.database, settings, message)
    later = await receive(
        job.database,
        settings,
        incoming(
            discord,
            sender="owner_discord",
            text="Focus on the termination clause",
        ),
    )
    assert original["arrival_sequence"] == 1 and later["arrival_sequence"] == 2
    async with job.database.transaction() as connection:
        assert await next_ready(connection, administrator) is None
        assert (await destination(connection, administrator))["platform"] == "discord"
        assert any(
            row["kind"] == "chat_message"
            for row in await local_blockers(connection, settings.node_id)
        )
    data = b"Immutable contract bytes"
    digest = hashlib.sha256(data).hexdigest()
    async with job.database.transaction() as connection:
        await connection.execute(
            "INSERT INTO file_store.stored_file "
            "(hash,bytes,media_type,backend_locator,availability_id) "
            "VALUES (%s,%s,'application/pdf','test-fixture',1)",
            (digest, len(data)),
        )
    cache, _ = store(tmp_path / "download", lambda request: httpx.Response(200, content=data))
    first = Attachment(hash=digest, filename="contract.pdf")
    second = Attachment(hash=digest, filename="terms.pdf")
    await store_attachment(job.database, cache, original["id"], 0, first)
    async with job.database.transaction() as connection:
        assert await next_ready(connection, administrator) is None
    await store_attachment(job.database, cache, original["id"], 1, second)
    async with job.database.transaction() as connection:
        ready = await next_ready(connection, administrator)
    assert ready["id"] == original["id"] and ready["text"] == "Review this contract"
    assert ready["attachments"] == [first.model_dump(), second.model_dump()]
    runtime = Runtime()
    runtime.client.release.set()
    harness = AgentHarness(job.database, settings, runtime, files=cache)
    request = CommanderText(
        request_id=original["id"],
        instance_id=administrator,
        text=ready["text"],
        attachments=ready["attachments"],
        source_message_id=original["id"],
    )
    result = await harness.commander_text(request)
    assert result["state"] == "completed" and result["source_message_id"] == original["id"]
    assert str(cache.directory / digest) in result["prompt"]
    async with job.database.transaction() as connection:
        next_message = await next_ready(connection, administrator)
        assert next_message["id"] == later["id"]
        assert (await destination(connection, administrator, source_message_id=original["id"]))[
            "platform"
        ] == "telegram"
        assert (await destination(connection, administrator))["platform"] == "discord"
        rows = await (
            await connection.execute(
                "SELECT kind_id,source_message_id FROM hangar.conversation_entry "
                "WHERE conversation_id=%s ORDER BY sequence",
                (result["conversation_id"],),
            )
        ).fetchall()
        assert rows == [
            {"kind_id": 1, "source_message_id": original["id"]},
            {"kind_id": 2, "source_message_id": original["id"]},
        ]
        saved = await (
            await connection.execute(
                "SELECT text FROM hangar.inbound_message WHERE id=%s",
                (original["id"],),
            )
        ).fetchone()
        assert saved["text"] == message.text and saved["text"] != result["prompt"]
        history = await window(
            job.database, connection, settings.cluster_id, result["conversation_id"], WindowQuery()
        )
        prompt, reply = history["items"]
        assert prompt["source_text"] == message.text and prompt["text"] == result["prompt"]
        assert reply["source_text"] is None
    assert (cache.directory / digest).read_bytes() == data
    assert await harness.commander_text(request) == result and len(runtime.client.calls) == 1
    await harness.close()


async def test_redelivery_edits_unrecognized_handles_and_intentional_duplicates(
    creation_job,
    administrator,
):
    job = creation_job
    settings, telegram, discord = await accounts(job, administrator)
    first = incoming(telegram)
    original = await receive(job.database, settings, first)
    latest = await receive(job.database, settings, incoming(discord, sender="owner_discord"))
    assert (
        await receive(job.database, settings, first.model_copy(update={"text": "changed"}))
        == original
    )
    for fields in ({"edited": True}, {"is_dm": False}, {"sender_handle": "someone_else"}):
        assert await receive(job.database, settings, first.model_copy(update=fields)) is None
    async with job.database.transaction() as connection:
        assert (await destination(connection, administrator))["source_message_id"] == latest["id"]
    repeated = await receive(job.database, settings, first.model_copy(update={"message_id": "2"}))
    assert repeated["arrival_sequence"] == 3 and repeated["id"] != original["id"]
    assert (
        await bind_account(job.database, settings, administrator, "telegram", "tg-bot") == telegram
    )
    with pytest.raises(ApiError) as error:
        await bind_account(job.database, settings, administrator, "telegram", "another-bot")
    assert error.value.body.code == "chat_account_conflict"
    with pytest.raises(ApiError):
        await bind_account(job.database, settings, job.instance_id, "discord", "worker-bot")
    async with job.database.transaction() as connection:
        with pytest.raises(psycopg.errors.CheckViolation):
            await connection.execute(
                "UPDATE hangar.inbound_message SET text='edited' WHERE id=%s",
                (original["id"],),
            )


async def test_source_prompt_requires_exact_original_and_cannot_skip_earlier_input(
    creation_job,
    administrator,
):
    job = creation_job
    settings, telegram, _ = await accounts(job, administrator)
    first = await receive(job.database, settings, incoming(telegram))
    second = await receive(job.database, settings, incoming(telegram, message_id="2"))
    for source, text, code in (
        (second["id"], "Original text", "message_not_ready"),
        (first["id"], "Invented prompt pretending to be original", "source_message_mismatch"),
    ):
        with pytest.raises(ApiError) as error:
            await accept_commander_text(
                job.database,
                settings,
                CommanderText(
                    request_id=uuid4(),
                    instance_id=administrator,
                    text=text,
                    source_message_id=source,
                ),
            )
        assert error.value.body.code == code
    async with job.database.transaction() as connection:
        row = await (
            await connection.execute("SELECT count(*) AS n FROM hangar.thread_turn")
        ).fetchone()
        assert row["n"] == 0


async def test_failed_file_download_keeps_the_whole_message_pending(
    creation_job,
    administrator,
    tmp_path,
):
    job = creation_job
    settings, telegram, _ = await accounts(job, administrator)
    original = await receive(
        job.database,
        settings,
        incoming(
            telegram,
            files=[
                {"filename": "contract.pdf", "remote_id": "document"},
            ],
        ),
    )
    cache, _ = store(tmp_path / "download", lambda request: httpx.Response(404))
    with pytest.raises(ApiError):
        await store_attachment(
            job.database,
            cache,
            original["id"],
            0,
            Attachment(hash="a" * 64, filename="contract.pdf"),
        )
    async with job.database.transaction() as connection:
        assert await next_ready(connection, administrator) is None
        assert (
            await (
                await connection.execute(
                    "SELECT state_id FROM hangar.inbound_delivery WHERE message_id=%s",
                    (original["id"],),
                )
            ).fetchone()
        )["state_id"] == 1
        assert (
            await (
                await connection.execute(
                    "SELECT count(*) AS n FROM hangar.file_in_inbound_attachment",
                )
            ).fetchone()
        )["n"] == 0


async def test_concurrent_admission_and_redelivery_share_one_monotonic_stream(
    creation_job,
    administrator,
):
    job = creation_job
    settings, telegram, discord = await accounts(job, administrator)
    messages = [
        incoming(
            telegram if index % 2 == 0 else discord,
            message_id=str(index),
            sender="owner_telegram" if index % 2 == 0 else "owner_discord",
        )
        for index in range(12)
    ]
    originals = await asyncio.gather(*(receive(job.database, settings, item) for item in messages))
    assert sorted(row["arrival_sequence"] for row in originals) == list(range(1, 13))
    repeated = await asyncio.gather(*(receive(job.database, settings, item) for item in messages))
    assert repeated == originals


async def test_shared_admission_scopes_replay_and_never_sets_private_destination(
    creation_job, administrator
):
    job = creation_job
    settings, telegram, _ = await accounts(job, administrator)
    shared = incoming(telegram).model_copy(
        update={"is_dm": False, "dm_id": "-101", "mentioned_account_id": "tg-bot", "topic_id": 8}
    )
    for change in ({"sender_handle": "other"}, {"mentioned_account_id": "wrong"}, {"edited": True}):
        assert await receive(job.database, settings, shared.model_copy(update=change)) is None
    first = await receive(job.database, settings, shared)
    other = await receive(job.database, settings, shared.model_copy(update={"dm_id": "-102"}))
    assert first["id"] != other["id"] and first["arrival_sequence"] == 1
    assert await receive(job.database, settings, shared) == first
    async with job.database.transaction() as connection:
        with pytest.raises(ApiError, match="Commander DM"):
            await destination(connection, administrator)
        route = await destination(connection, administrator, source_message_id=first["id"])
        assert (route["dm_id"], route["topic_id"]) == ("-101", 8)
