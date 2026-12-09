"""Durable chat output preserves reply routing and never resends an uncertain write."""

import asyncio
import hashlib
from contextlib import AsyncExitStack
from types import SimpleNamespace
from uuid import uuid4

import httpx
import psycopg
import pytest
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_harness.turn import CommanderText
from hangar.chat_adapter.inbox import destination, receive
from hangar.chat_adapter.outgoing import Outgoing, enqueue
from hangar.chat_adapter.transport import TransportError
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.conversation.record import EntryDraft, append
from hangar.task_delivery.files import AttachmentCache
from test_attachment_cache import store
from test_chat_inbox import accounts, incoming
from test_harness_runtime import Runtime
from wingman_wire.models import Attachment


class Sink:
    def __init__(self):
        self.calls = []
        self.failure = None
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()

    async def send_text(self, dm_id, text, *, request_id, topic_id=None):
        self.calls.append((dm_id, text, request_id))
        self.entered.set()
        await self.release.wait()
        if self.failure:
            raise self.failure
        return str(len(self.calls))

    async def send_file(self, dm_id, path, filename, *, request_id, topic_id=None):
        self.calls.append((dm_id, filename, request_id, path.read_bytes()))
        return str(len(self.calls))


@pytest.fixture
async def chat_output(creation_job, administrator, tmp_path):
    job = creation_job
    settings, telegram, discord = await accounts(job, administrator)
    sinks = {telegram: Sink(), discord: Sink()}
    original = await receive(job.database, settings, incoming(telegram))
    cache = AttachmentCache(settings, directory=tmp_path / "files")
    outbox = Outgoing(job.database, settings, cache, sinks)

    async def output(text="Exact reply", *, source=None, attachments=()):
        async with job.database.transaction() as connection:
            conversation = await (
                await connection.execute(
                    "SELECT id FROM hangar.conversation WHERE instance_id=%s",
                    (administrator,),
                )
            ).fetchone()
            entry = await append(
                connection,
                conversation["id"],
                EntryDraft(
                    kind="result",
                    actor={"kind": "agent", "id": administrator},
                    text=text,
                    attachments=list(attachments),
                    source_message_id=source,
                ),
            )
            queued = await enqueue(connection, administrator, entry["id"])
            assert await enqueue(connection, administrator, entry["id"]) == queued
            return queued

    return SimpleNamespace(
        job=job,
        settings=settings,
        telegram=telegram,
        discord=discord,
        original=original,
        sinks=sinks,
        cache=cache,
        outbox=outbox,
        output=output,
    )


async def test_direct_reply_uses_source_and_unsolicited_chooses_latest_dm_at_send(chat_output):
    data = chat_output
    direct = await data.output(source=data.original["id"])
    followup = await data.output("Follow-up")
    async with data.job.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT account_id,selected_at FROM hangar.outgoing_message WHERE id=%s",
                (followup,),
            )
        ).fetchone()
        assert row == {"account_id": None, "selected_at": None}
    await receive(
        data.job.database,
        data.settings,
        incoming(data.discord, sender="owner_discord", text="Now looking on Discord"),
    )
    await data.outbox.process(direct)
    await data.outbox.process(followup)
    assert data.sinks[data.telegram].calls[0][:2] == (f"dm-{data.telegram}", "Exact reply")
    assert data.sinks[data.discord].calls[0][:2] == (f"dm-{data.discord}", "Follow-up")


async def test_coding_reply_stays_in_conversation_with_two_reachable_chat_destinations(
    chat_output, administrator
):
    data = chat_output
    database = data.job.database
    runtime = Runtime()
    runtime.client.release.set()
    harness = AgentHarness(database, data.settings, runtime)
    discord = await receive(
        database,
        data.settings,
        incoming(data.discord, sender="owner_discord", text="A Discord turn"),
    )
    try:
        replies = {}
        for original, text in ((data.original, "Original text"), (discord, "A Discord turn")):
            result = await harness.commander_text(
                CommanderText(
                    request_id=original["id"],
                    instance_id=administrator,
                    text=text,
                    source_message_id=original["id"],
                )
            )
            assert result["state"] == "completed"
            replies[original["id"]] = result["output"]
        coding = await harness.commander_text(
            CommanderText(
                request_id=uuid4(),
                instance_id=administrator,
                text="A Coding-only turn",
                coding_client=True,
            )
        )
        assert coding["state"] == "completed" and coding["source_message_id"] is None
        assert coding["output_entry_id"]
        async with database.transaction() as connection:
            assert (await destination(connection, administrator))["platform"] == "discord"
            messages = await (
                await connection.execute(
                    "SELECT id,source_message_id FROM hangar.outgoing_message WHERE instance_id=%s",
                    (administrator,),
                )
            ).fetchall()
        assert {message["source_message_id"] for message in messages} == set(replies)
        assert len(messages) == 2
        for message in messages:
            await data.outbox.process(message["id"])
        for account, original in ((data.telegram, data.original), (data.discord, discord)):
            calls = data.sinks[account].calls
            assert len(calls) == 1 and calls[0][:2] == (f"dm-{account}", replies[original["id"]])
    finally:
        await harness.close()


async def test_parallel_workers_send_once_without_holding_any_pool_slots(chat_output):
    data = chat_output
    message_id = await data.output(source=data.original["id"])
    sink = data.sinks[data.telegram]
    sink.release.clear()
    jobs = [asyncio.create_task(data.outbox.process(message_id)) for _ in range(8)]
    try:
        await asyncio.wait_for(sink.entered.wait(), 3)
        # Complete the other contenders before inspecting pool availability.
        await asyncio.sleep(0.1)
        async with AsyncExitStack() as stack:
            for _ in range(data.settings.database.pool_max):
                await asyncio.wait_for(
                    stack.enter_async_context(data.job.database.pool.connection()), 3
                )
        sink.release.set()
        await asyncio.wait_for(asyncio.gather(*jobs), 3)
        assert len(sink.calls) == 1
    finally:
        sink.release.set()
        for job in jobs:
            if not job.done():
                job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


async def test_lost_reply_is_retained_as_uncertain_and_never_sent_again(chat_output):
    data = chat_output
    message_id = await data.output(source=data.original["id"])
    sink = data.sinks[data.telegram]
    sink.failure = TransportError("platform_reply_unconfirmed", retryable=True, uncertain=True)
    await data.outbox.process(message_id)
    await data.outbox.recover()
    sink.failure = None
    await data.outbox.process(message_id)
    assert len(sink.calls) == 1
    async with data.job.database.transaction() as connection:
        assert (
            await (
                await connection.execute(
                    "SELECT state_id FROM hangar.outgoing_message WHERE id=%s",
                    (message_id,),
                )
            ).fetchone()
        )["state_id"] == 4


@pytest.mark.parametrize("retry_after", [None, 25])
async def test_known_failure_retries_the_same_part_only_after_its_retry_time(
    chat_output, retry_after
):
    data = chat_output
    message_id = await data.output(source=data.original["id"])
    sink = data.sinks[data.telegram]
    sink.failure = TransportError("platform_unreachable", retryable=True, retry_after=retry_after)
    await data.outbox.process(message_id)
    await data.outbox.process(message_id)
    assert len(sink.calls) == 1
    async with data.job.database.transaction() as connection:
        delayed = await (
            await connection.execute(
                "SELECT extract(epoch FROM retry_at-last_attempt_at) AS delay "
                "FROM hangar.outgoing_part WHERE message_id=%s",
                (message_id,),
            )
        ).fetchone()
        assert delayed["delay"] >= (retry_after or 2)
        await connection.execute(
            "UPDATE hangar.outgoing_part SET retry_at=clock_timestamp()-interval '1 second' "
            "WHERE message_id=%s",
            (message_id,),
        )
    sink.failure = None
    await data.outbox.process(message_id)
    assert len(sink.calls) == 2 and sink.calls[0][2] == sink.calls[1][2]
    async with data.job.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT state_id,attempt_count FROM hangar.outgoing_part WHERE message_id=%s",
                (message_id,),
            )
        ).fetchone()
        assert row == {"state_id": 3, "attempt_count": 2}


async def test_restart_holds_a_durably_claimed_part_without_repeating_possible_effect(chat_output):
    data = chat_output
    message_id = await data.output(source=data.original["id"])
    _, parts = await data.outbox.prepare(message_id)
    assert await data.outbox.claim(message_id, parts[0]["id"])
    restarted = Outgoing(data.job.database, data.settings, data.cache, data.sinks)
    await restarted.recover()
    await restarted.process(message_id)
    assert not data.sinks[data.telegram].calls
    async with data.job.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT state_id,error_code FROM hangar.outgoing_part WHERE message_id=%s",
                (message_id,),
            )
        ).fetchone()
        assert row == {"state_id": 4, "error_code": "chat_send_uncertain_after_restart"}


async def test_all_files_are_ready_before_any_text_is_sent_and_names_and_bytes_survive(
    chat_output,
    tmp_path,
):
    data = chat_output
    content = b"Exact attachment bytes"
    digest = hashlib.sha256(content).hexdigest()
    async with data.job.database.transaction() as connection:
        await connection.execute(
            "INSERT INTO file_store.stored_file "
            "(hash,bytes,media_type,backend_locator,availability_id) "
            "VALUES (%s,%s,'application/pdf','test-fixture',1)",
            (digest, len(content)),
        )
    text = "🛩" * 1300
    message_id = await data.output(
        text,
        source=data.original["id"],
        attachments=[
            Attachment(hash=digest, filename="Original contract.pdf"),
        ],
    )
    available = False

    def download(request):
        return httpx.Response(200, content=content) if available else httpx.Response(503)

    cache, _ = store(tmp_path / "verified", download)
    data.outbox.files = cache
    await data.outbox.process(message_id)
    assert not data.sinks[data.telegram].calls
    available = True
    async with data.job.database.transaction() as connection:
        await connection.execute(
            "UPDATE hangar.outgoing_part SET retry_at=NULL WHERE message_id=%s",
            (message_id,),
        )
    await data.outbox.process(message_id)
    calls = data.sinks[data.telegram].calls
    assert "".join(call[1] for call in calls[:2]) == text
    assert calls[-1][1] == "Original contract.pdf" and calls[-1][3] == content
    async with data.job.database.transaction() as connection:
        assert (
            await (
                await connection.execute(
                    "SELECT state_id FROM hangar.outgoing_message WHERE id=%s",
                    (message_id,),
                )
            ).fetchone()
        )["state_id"] == 3
        with pytest.raises(psycopg.errors.CheckViolation):
            await connection.execute(
                "UPDATE hangar.outgoing_part SET external_message_id='changed' WHERE message_id=%s",
                (message_id,),
            )


async def test_native_timeout_queues_one_safe_reply_without_restarting_the_turn(chat_output):
    data = chat_output
    runtime = Runtime()
    runtime.client.failure = RequestTimeout("Private provider failure details")
    runtime.client.release.set()
    instance_id = None
    async with data.job.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT instance_id FROM hangar.chat_account WHERE id=%s",
                (data.telegram,),
            )
        ).fetchone()
        instance_id = row["instance_id"]
    harness = AgentHarness(data.job.database, data.settings, runtime)
    request = CommanderText(
        request_id=data.original["id"],
        instance_id=instance_id,
        text="Original text",
        source_message_id=data.original["id"],
    )
    try:
        result = await harness.commander_text(request)
        assert result["state"] == "uncertain" and result["error_code"] == "timeout"
        assert "Private" not in result["output"]
        assert await harness.commander_text(request) == result
        async with data.job.database.transaction() as connection:
            rows = await (
                await connection.execute("SELECT id FROM hangar.outgoing_message")
            ).fetchall()
        assert len(rows) == 1
        await data.outbox.process(rows[0]["id"])
        assert data.sinks[data.telegram].calls[0][1] == result["output"]
        assert len(runtime.client.calls) == 1
    finally:
        await harness.close()


async def test_topic_reply_parts_keep_source_after_new_dm_and_another_topic(
    chat_output, administrator
):
    from urllib.parse import parse_qs

    from hangar.chat_adapter.telegram import Telegram
    from pydantic import SecretStr

    data = chat_output
    message = incoming(data.telegram).model_copy(
        update={"is_dm": False, "mentioned_account_id": "tg-bot", "dm_id": "-101", "topic_id": 8}
    )
    first = await receive(data.job.database, data.settings, message)
    direct = await data.output("a" * 2001, source=first["id"])
    await receive(data.job.database, data.settings, incoming(data.discord, sender="owner_discord"))
    await receive(
        data.job.database,
        data.settings,
        message.model_copy(update={"message_id": "2", "topic_id": 9}),
    )
    followup = await data.output("Private follow-up")
    sent = []

    def post(request):
        sent.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(sent)}})

    bot = Telegram(SecretStr("fake"), transport=httpx.MockTransport(post))
    data.outbox.adapters[data.telegram] = bot
    try:
        await data.outbox.process(direct)
        await data.outbox.process(followup)
        assert [(part["chat_id"], part["message_thread_id"]) for part in sent] == [
            (["-101"], ["8"])
        ] * 2
        assert data.sinks[data.discord].calls[0][:2] == (f"dm-{data.discord}", "Private follow-up")
    finally:
        await bot.close()
