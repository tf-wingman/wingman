"""Verify the native identity before binding, and retain the polling cursor across restart."""

import asyncio
from types import SimpleNamespace

import pytest
from hangar.chat_adapter.account import Account
from wingman_wire.settings import ChatAccountSettings


def holder(job):
    return SimpleNamespace(
        database=job.database,
        settings=job.settings,
        adapters={},
        wake=asyncio.Event(),
        ingress=SimpleNamespace(accept=None),
    )


def config(instance_id):
    return ChatAccountSettings(
        instance_id=instance_id,
        platform="telegram",
        external_account_id="123",
        token_env="UNSET_ACCOUNT_TEST_TOKEN",
    )


async def error(worker):
    async with asyncio.timeout(3):
        while worker.state != "error":
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("reason", ["wrong_group", "wrong_identity", "missing_credentials"])
async def test_invalid_accounts_never_listen_or_publish_a_binding(
    creation_job, administrator, reason, monkeypatch
):
    monkeypatch.delenv("UNSET_ACCOUNT_TEST_TOKEN", raising=False)
    job = creation_job
    called = []

    class Peer:
        async def identity(self):
            return "different-bot"

        async def listen(self, *args, **kwargs):
            raise AssertionError("An invalid account must not listen")

        async def close(self):
            pass

    def factory(config):
        called.append(True)
        return Peer()

    worker = Account(
        holder(job),
        config(job.instance_id if reason == "wrong_group" else administrator),
        **({} if reason == "missing_credentials" else {"factory": factory}),
    )
    task = asyncio.create_task(worker.run())
    try:
        await error(worker)
        assert (
            worker.error_code
            == {
                "wrong_group": "chat_instance_unavailable",
                "wrong_identity": "platform_account_mismatch",
                "missing_credentials": "chat_credentials_unconfigured",
            }[reason]
        )
        assert len(called) == (1 if reason == "wrong_identity" else 0)
        async with job.database.transaction() as connection:
            assert (
                await (
                    await connection.execute("SELECT count(*) AS n FROM hangar.chat_account")
                ).fetchone()
            )["n"] == 0
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_checkpoint_is_monotonic_and_a_restarted_listener_uses_it(
    creation_job, administrator
):
    job, peers = creation_job, []

    class Peer:
        def __init__(self):
            self.started = asyncio.Event()
            self.connected = asyncio.Event()
            self.cursor = None

        async def identity(self):
            return "123"

        async def listen(self, accept, *, cursor, checkpoint):
            self.cursor = cursor
            self.started.set()
            await asyncio.Event().wait()

        async def close(self):
            self.connected.clear()

    def factory(config):
        peer = Peer()
        peers.append(peer)
        return peer

    service = holder(job)
    workers = [Account(service, config(administrator), factory=factory) for _ in range(2)]
    tasks = []
    try:
        tasks.append(asyncio.create_task(workers[0].run()))
        async with asyncio.timeout(3):
            while not peers:
                await asyncio.sleep(0.01)
            await peers[0].started.wait()
        assert peers[0].cursor is None
        await workers[0].checkpoint(7)
        tasks[0].cancel()
        await asyncio.gather(tasks[0], return_exceptions=True)
        assert workers[0].account_id not in service.adapters
        tasks.append(asyncio.create_task(workers[1].run()))
        async with asyncio.timeout(3):
            while len(peers) != 2:
                await asyncio.sleep(0.01)
            await peers[1].started.wait()
        assert peers[1].cursor == 7 and workers[0].account_id == workers[1].account_id
        await workers[1].checkpoint(3)
        async with job.database.transaction() as connection:
            assert (
                await (
                    await connection.execute(
                        "SELECT cursor FROM hangar.chat_account_state WHERE account_id=%s",
                        (workers[1].account_id,),
                    )
                ).fetchone()
            )["cursor"] == 7
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
