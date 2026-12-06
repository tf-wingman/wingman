"""Node admission preserves order across platform batches, slow commits and caller cancellation."""

import asyncio
from types import SimpleNamespace

import discord
import httpx
import psycopg
import pytest
from hangar.chat_adapter.discord.bot import Gateway
from hangar.chat_adapter.inbox import receive
from hangar.chat_adapter.ingress import Ingress
from hangar.chat_adapter.telegram import Telegram
from hangar.chat_adapter.transport import TransportError
from pydantic import SecretStr
from test_chat_inbox import accounts, incoming


async def test_cross_platform_batch_arrival_is_not_reordered_by_a_slow_first_commit(
    creation_job,
    administrator,
):
    job = creation_job
    settings, telegram, discord_account = await accounts(job, administrator)
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow(database, settings, message):
        if message.text == "Telegram first":
            entered.set()
            await release.wait()
        return await receive(database, settings, message)

    ingress = Ingress(job.database, settings, record=slow)
    consumer = asyncio.create_task(ingress.run())

    def response(request):
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": [
                    {
                        "update_id": index,
                        "message": {
                            "message_id": index,
                            "chat": {"id": 555, "type": "private"},
                            "from": {"id": 1, "username": "owner_telegram"},
                            "text": text,
                        },
                    }
                    for index, text in ((1, "Telegram first"), (2, "Telegram second"))
                ],
            },
        )

    bot = Telegram(
        SecretStr("123:TEST_TOKEN"), account_id=telegram, transport=httpx.MockTransport(response)
    )
    checkpoints = []

    async def checkpoint(value):
        checkpoints.append(value)
        if value == 3:
            raise asyncio.CancelledError

    polling = asyncio.create_task(bot.listen(ingress.accept, checkpoint=checkpoint))
    discord_receipt = None
    try:
        await asyncio.wait_for(entered.wait(), 3)
        assert (
            ingress.queue.qsize() == 1
        )  # Both received Telegram headers already entered admission.
        owner = SimpleNamespace(
            account_id=discord_account, accept=ingress.accept, messages=asyncio.Queue()
        )
        async with Gateway(owner) as gateway:
            discord_receipt = asyncio.create_task(
                gateway.on_message(
                    SimpleNamespace(
                        id=3,
                        content="Discord third",
                        attachments=[],
                        channel=SimpleNamespace(id=666, type=discord.ChannelType.private),
                        author=SimpleNamespace(name="owner_discord", bot=False),
                    )
                )
            )
            await asyncio.sleep(0)
            assert ingress.queue.qsize() == 2 and checkpoints == []
            release.set()
            await asyncio.wait_for(discord_receipt, 3)
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(polling, 3)
        async with job.database.transaction() as connection:
            rows = await (
                await connection.execute(
                    "SELECT text,arrival_sequence FROM hangar.inbound_message "
                    "ORDER BY arrival_sequence",
                )
            ).fetchall()
            assert [(row["text"], row["arrival_sequence"]) for row in rows] == [
                ("Telegram first", 1),
                ("Telegram second", 2),
                ("Discord third", 3),
            ]
        assert checkpoints == [2, 3]
    finally:
        release.set()
        for task in (consumer, polling, discord_receipt):
            if task and not task.done():
                task.cancel()
        await asyncio.gather(
            *[task for task in (consumer, polling, discord_receipt) if task], return_exceptions=True
        )
        await bot.close()


async def test_lost_commit_reply_keeps_order_and_cancelling_receipt_does_not_discard_input(
    creation_job,
    administrator,
):
    job = creation_job
    settings, telegram, discord_account = await accounts(job, administrator)
    calls = []
    failed = asyncio.Event()

    async def lost_commit(database, settings, message):
        original = await receive(database, settings, message)
        calls.append(message.text)
        if len(calls) == 1:
            failed.set()
            raise psycopg.OperationalError("Lost commit acknowledgement")
        return original

    ingress = Ingress(job.database, settings, record=lost_commit, retry_delay=0.01)
    consumer = asyncio.create_task(ingress.run())
    first = incoming(telegram, text="First original")
    receipts = [
        ingress.accept(first),
        ingress.accept(
            incoming(
                discord_account,
                sender="owner_discord",
                text="Second original",
            )
        ),
    ]
    final = incoming(telegram, message_id="2", text="Cancelled caller, retained original")
    cancelled = ingress.accept(final)
    cancelled.cancel()
    final.text = "A mutation after admission must not rewrite the original"
    try:
        await asyncio.wait_for(failed.wait(), 3)
        results = await asyncio.wait_for(asyncio.gather(*receipts), 3)
        assert [row["arrival_sequence"] for row in results] == [1, 2]
        for _ in range(100):
            async with job.database.transaction() as connection:
                rows = await (
                    await connection.execute(
                        "SELECT text,arrival_sequence FROM hangar.inbound_message "
                        "ORDER BY arrival_sequence",
                    )
                ).fetchall()
            if len(rows) == 3:
                break
            await asyncio.sleep(0.01)
        assert [(row["text"], row["arrival_sequence"]) for row in rows] == [
            ("First original", 1),
            ("Second original", 2),
            ("Cancelled caller, retained original", 3),
        ]
        assert calls[:2] == ["First original", "First original"]
    finally:
        consumer.cancel()
        await asyncio.gather(consumer, return_exceptions=True)


async def test_shutdown_releases_receipts_that_were_not_committed(creation_job, administrator):
    job = creation_job
    settings, telegram, _ = await accounts(job, administrator)
    entered = asyncio.Event()

    async def blocked(*args):
        entered.set()
        await asyncio.Event().wait()

    ingress = Ingress(job.database, settings, record=blocked)
    first = ingress.accept(incoming(telegram))
    second = ingress.accept(incoming(telegram, message_id="2"))
    consumer = asyncio.create_task(ingress.run())
    await asyncio.wait_for(entered.wait(), 3)
    consumer.cancel()
    await asyncio.gather(consumer, return_exceptions=True)
    ingress.close()
    assert first.cancelled() and second.cancelled()
    await asyncio.wait_for(ingress.queue.join(), 1)
    with pytest.raises(TransportError):
        await ingress.accept(incoming(telegram, message_id="3"))
