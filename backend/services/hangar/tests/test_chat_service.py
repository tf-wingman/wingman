"""Supervised chat stores complete input, runs one thread and routes its replies."""

import asyncio
from uuid import uuid4

import psycopg
from hangar.agent_harness.runtime import AgentHarness
from hangar.chat_adapter.inbox import Incoming
from hangar.chat_adapter.service import ChatService
from test_chat_transfer import transfer_store as transfer_store
from test_harness_runtime import Runtime
from wingman_wire.settings import ChatAccountSettings


class Bus:
    def __init__(self):
        self.peers = {}
        self.sent = []
        self.file_started = asyncio.Event()
        self.file_release = asyncio.Event()
        self.content = b"Exact contract bytes"
        self.identities = {"telegram": "tg-bot", "discord": "discord-bot"}
        self.calls = 0

    def factory(self, config):
        self.calls += 1
        bus = self

        class Peer:
            def __init__(self):
                self.queue = asyncio.Queue()
                self.connected = asyncio.Event()
                self.cursor = None
                self.closed = False
                self.account_id = None

            async def identity(self):
                return bus.identities[config.platform]

            async def listen(self, accept, *, cursor=None, checkpoint=None):
                self.cursor = cursor
                self.connected.set()
                while True:
                    message = await self.queue.get()
                    await accept(message.model_copy(update={"account_id": self.account_id}))
                    if checkpoint and config.platform == "telegram":
                        await checkpoint(int(message.message_id) + 1)

            async def download(self, remote_id, path):
                bus.file_started.set()
                await bus.file_release.wait()
                path.write_bytes(bus.content)

            async def send_text(self, dm_id, text, *, request_id, topic_id=None):
                bus.sent.append((config.platform, dm_id, text, request_id))
                return str(len(bus.sent))

            async def send_file(self, dm_id, path, filename, *, request_id, topic_id=None):
                raise AssertionError("The test agent returned only text")

            async def close(self):
                self.closed = True
                self.connected.clear()

        peer = Peer()
        self.peers[config.platform] = peer
        return peer


async def until(predicate, *, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


def configuration(data):
    return data.settings.model_copy(
        update={
            "chat_accounts": [
                ChatAccountSettings(
                    instance_id=data.administrator,
                    platform=platform,
                    external_account_id=external,
                    token_env="UNUSED_TEST_CREDENTIAL",
                )
                for platform, external in (("telegram", "tg-bot"), ("discord", "discord-bot"))
            ]
        }
    )


async def test_supervised_delayed_file_cross_platform_reply_and_restart_replay(transfer_store):
    data, bus = transfer_store, Bus()
    settings = configuration(data)
    runtime = Runtime()
    harness = AgentHarness(data.job.database, settings, runtime, files=data.cache)
    service = ChatService(
        data.job.database,
        settings,
        harness,
        factory=bus.factory,
        transport=data.transport,
        poll_interval=0.02,
    )
    running = asyncio.create_task(service.run())
    restarted = next_service = None
    try:
        await until(lambda: len(service.adapters) == 2)
        first = Incoming(
            account_id=uuid4(),
            message_id="1",
            dm_id="9001",
            sender_handle="owner_telegram",
            text="Review this contract",
            attachments=[
                {"filename": "Contract.pdf", "remote_id": "original-file"},
            ],
        )
        bus.peers["telegram"].queue.put_nowait(first)
        await asyncio.wait_for(bus.file_started.wait(), 3)
        bus.peers["discord"].queue.put_nowait(
            Incoming(
                account_id=uuid4(),
                message_id="2",
                dm_id="9002",
                sender_handle="owner_discord",
                text="Also check termination",
                attachments=[],
            )
        )
        for _ in range(100):
            async with data.job.database.transaction() as connection:
                rows = await (
                    await connection.execute(
                        "SELECT text,arrival_sequence FROM hangar.inbound_message "
                        "ORDER BY arrival_sequence",
                    )
                ).fetchall()
            if len(rows) == 2:
                break
            await asyncio.sleep(0.01)
        assert [row["text"] for row in rows] == ["Review this contract", "Also check termination"]
        assert runtime.client.calls == [] and bus.sent == []
        bus.file_release.set()
        await asyncio.wait_for(runtime.client.started.wait(), 5)
        assert (
            len(runtime.client.calls) == 1
            and "Contract.pdf" in runtime.client.calls[0][1][0]["text"]
        )
        runtime.client.release.set()
        await until(lambda: len(bus.sent) == 2)
        assert [(row[0], row[1]) for row in bus.sent] == [("telegram", "9001"), ("discord", "9002")]
        assert len(runtime.client.calls) == 2
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
        await service.close()
        assert all(peer.closed for peer in bus.peers.values())
        next_service = ChatService(
            data.job.database,
            settings,
            harness,
            factory=bus.factory,
            transport=data.transport,
            poll_interval=0.02,
        )
        restarted = asyncio.create_task(next_service.run())
        await until(
            lambda: (
                len(next_service.adapters) == 2
                and all(peer.connected.is_set() for peer in bus.peers.values())
            )
        )
        assert bus.peers["telegram"].cursor == 2
        bus.peers["telegram"].queue.put_nowait(first)
        await asyncio.sleep(0.1)
        assert len(bus.sent) == 2 and len(runtime.client.calls) == 2
        async with data.job.database.transaction() as connection:
            entries = await (
                await connection.execute(
                    "SELECT e.source_message_id,e.kind_id FROM hangar.conversation_entry e "
                    "JOIN hangar.conversation c ON c.id=e.conversation_id "
                    "WHERE c.instance_id=%s ORDER BY e.sequence",
                    (data.administrator,),
                )
            ).fetchall()
            assert [entry["kind_id"] for entry in entries] == [1, 2, 1, 2]
            assert entries[0]["source_message_id"] == entries[1]["source_message_id"]
            assert entries[2]["source_message_id"] == entries[3]["source_message_id"]
    finally:
        for task in (running, restarted):
            if task and not task.done():
                task.cancel()
        await asyncio.gather(
            *[task for task in (running, restarted) if task], return_exceptions=True
        )
        await service.close()
        if next_service:
            await next_service.close()
        await harness.close()


async def test_account_mismatch_does_not_listen_or_take_down_other_accounts(transfer_store):
    data, bus = transfer_store, Bus()
    settings = configuration(data)
    bus.identities["telegram"] = "another-account"
    runtime = Runtime()
    harness = AgentHarness(data.job.database, settings, runtime, files=data.cache)
    service = ChatService(
        data.job.database,
        settings,
        harness,
        factory=bus.factory,
        transport=data.transport,
        poll_interval=0.02,
    )
    running = asyncio.create_task(service.run())
    try:
        await until(
            lambda: (
                service.accounts[0].error_code == "platform_account_mismatch"
                and len(service.adapters) == 1
            )
        )
        assert not running.done() and bus.peers["telegram"].closed
        assert not bus.peers["telegram"].connected.is_set()
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
        await service.close()
        await harness.close()


async def test_failed_receipt_commit_is_recovered_without_another_network_send(transfer_store):
    data, bus = transfer_store, Bus()
    settings = configuration(data)
    runtime = Runtime()
    runtime.client.release.set()
    harness = AgentHarness(data.job.database, settings, runtime, files=data.cache)
    service = ChatService(
        data.job.database,
        settings,
        harness,
        factory=bus.factory,
        transport=data.transport,
        poll_interval=0.02,
    )
    original_recover = service.outgoing.recover
    recovery_attempts = 0

    async def lost_receipt(*args, **kwargs):
        raise psycopg.OperationalError("Database receipt commit was not acknowledged")

    async def recovering(message_id=None):
        nonlocal recovery_attempts
        if message_id is not None:
            recovery_attempts += 1
            if recovery_attempts == 1:
                raise psycopg.OperationalError("Database is still unavailable")
        await original_recover(message_id)

    service.outgoing.finish = lost_receipt
    service.outgoing.recover = recovering
    running = asyncio.create_task(service.run())
    try:
        await until(lambda: len(service.adapters) == 2)
        bus.peers["telegram"].queue.put_nowait(
            Incoming(
                account_id=uuid4(),
                message_id="1",
                dm_id="9001",
                sender_handle="owner_telegram",
                text="One request",
                attachments=[],
            )
        )
        async with asyncio.timeout(5):
            while True:
                async with data.job.database.transaction() as connection:
                    row = await (
                        await connection.execute(
                            "SELECT state_id,error_code FROM hangar.outgoing_message",
                        )
                    ).fetchone()
                if row and row["state_id"] == 4:
                    break
                await asyncio.sleep(0.01)
        assert len(bus.sent) == 1 and len(runtime.client.calls) == 1
        assert row["error_code"] == "chat_send_receipt_unconfirmed"
        assert recovery_attempts >= 2 and not running.done()
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
        await service.close()
        await harness.close()
