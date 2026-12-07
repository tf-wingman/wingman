"""Discord's actual message parser and isolated HTTP transports cover the adapter boundary."""

import asyncio
import json
import logging
from types import SimpleNamespace
from uuid import uuid4

import discord
import httpx
import pytest
from hangar.chat_adapter.discord import Discord
from hangar.chat_adapter.discord.bot import Gateway, decode
from hangar.chat_adapter.transport import TransportError
from pydantic import SecretStr


class Native:
    def __init__(self, adapter):
        self.user = SimpleNamespace(id=123, bot=True)
        self.connected = asyncio.Event()
        self.closed = False
        self.message = SimpleNamespace(attachments=[])
        self.channel = SimpleNamespace(
            type=discord.ChannelType.private, fetch_message=self.fetch_message
        )

    async def login(self, token):
        assert token == "PRIVATE_BOT_TOKEN"

    async def connect(self, *, reconnect):
        assert reconnect
        self.connected.set()
        await asyncio.Event().wait()

    async def fetch_channel(self, channel_id):
        assert channel_id == 555
        return self.channel

    async def fetch_message(self, message_id):
        assert message_id == 666
        return self.message

    async def close(self):
        self.closed = True


def adapter(handler):
    return Discord(
        SecretStr("PRIVATE_BOT_TOKEN"),
        account_id=uuid4(),
        transport=httpx.MockTransport(handler),
        client_factory=Native,
    )


async def test_installed_sdk_message_parser_preserves_dm_text_filename_and_identity():
    owner = SimpleNamespace(account_id=uuid4(), messages=asyncio.Queue())
    async with Gateway(owner) as client:
        payload = {
            "id": "666",
            "channel_id": "555",
            "content": "Exact message\n🛩",
            "author": {"id": "10", "username": "owner", "discriminator": "0", "avatar": None},
            "timestamp": "2026-12-06T01:00:00+00:00",
            "edited_timestamp": None,
            "tts": False,
            "mention_everyone": False,
            "pinned": False,
            "type": 0,
            "mentions": [],
            "mention_roles": [],
            "embeds": [],
            "flags": 0,
            "attachments": [
                {
                    "id": "777",
                    "filename": "contract.pdf",
                    "size": 12,
                    "url": "https://cdn.discordapp.com/attachments/555/777/contract.pdf",
                    "proxy_url": "https://media.discordapp.net/attachments/555/777/contract.pdf",
                }
            ],
        }
        client._connection.parse_message_create(payload)
        original = await asyncio.wait_for(owner.messages.get(), 2)
        assert original.account_id == owner.account_id and original.text == "Exact message\n🛩"
        assert original.sender_handle == "owner" and original.dm_id == "555"
        assert original.attachments[0].model_dump() == {
            "filename": "contract.pdf",
            "remote_id": "555/666/777",
        }
        for channel_type, bot in (
            (discord.ChannelType.group, False),
            (discord.ChannelType.private, True),
        ):
            assert (
                decode(
                    owner.account_id,
                    SimpleNamespace(
                        channel=SimpleNamespace(type=channel_type),
                        author=SimpleNamespace(bot=bot),
                    ),
                )
                is None
            )


async def test_identity_and_listener_cleanup_after_accepted_message():
    bot = adapter(lambda request: httpx.Response(500))
    accepted, finished = [], asyncio.Event()

    async def receive(message):
        accepted.append(message)
        finished.set()

    try:
        assert await bot.identity() == "123"
        listening = asyncio.create_task(bot.listen(receive))
        await asyncio.wait_for(bot.client.connected.wait(), 2)
        bot.messages.put_nowait("original-dm")
        await asyncio.wait_for(finished.wait(), 2)
        listening.cancel()
        with pytest.raises(asyncio.CancelledError):
            await listening
        assert accepted == ["original-dm"]
    finally:
        await bot.close()
    assert bot.client.closed


async def test_text_and_file_writes_preserve_destination_and_use_stable_native_nonce(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"id": "999"})

    bot = adapter(handler)
    path = tmp_path / "file"
    path.write_bytes(b"Exact bytes\x00")
    request_id = uuid4()
    try:
        assert await bot.send_text("555", "Exact reply\n🛩", request_id=request_id) == "999"
        assert await bot.send_text("555", "Exact reply\n🛩", request_id=request_id) == "999"
        payload = json.loads(requests[0].content)
        assert payload["content"] == "Exact reply\n🛩"
        assert payload["allowed_mentions"] == {"parse": []} and payload["enforce_nonce"]
        assert len(payload["nonce"]) == 25 and requests[0].content == requests[1].content
        assert requests[0].url.path == "/api/v10/channels/555/messages"
        assert requests[0].headers["authorization"] == "Bot PRIVATE_BOT_TOKEN"
        assert await bot.send_file("555", path, "contract.bin", request_id=uuid4()) == "999"
        assert b'filename="contract.bin"' in requests[2].content
        assert b"Exact bytes\x00" in requests[2].content
    finally:
        await bot.close()


@pytest.mark.parametrize("failure", ["connect", "lost_reply", "rate_limit", "server"])
async def test_one_write_attempt_exposes_known_rejection_or_uncertainty(failure):
    calls = []

    def handler(request):
        calls.append(request)
        if failure == "connect":
            raise httpx.ConnectError("PRIVATE_BOT_TOKEN", request=request)
        if failure == "lost_reply":
            raise httpx.ReadError("PRIVATE_BOT_TOKEN", request=request)
        return httpx.Response(
            429 if failure == "rate_limit" else 500,
            json={"retry_after": 4, "message": "PRIVATE_BOT_TOKEN"},
        )

    bot = adapter(handler)
    try:
        with pytest.raises(TransportError) as error:
            await bot.send_text("555", "reply")
        assert len(calls) == 1
        assert error.value.uncertain == (failure in ("lost_reply", "server"))
        assert error.value.retryable and "PRIVATE_BOT_TOKEN" not in str(error.value)
    finally:
        await bot.close()


@pytest.mark.parametrize("failure", [None, "short", "removed"])
async def test_download_retrieves_original_attachment_without_sending_bot_token_to_cdn(
    tmp_path,
    caplog,
    failure,
):
    data, requests = b"Exact file bytes", []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=data if failure is None else b"partial")

    bot = adapter(handler)
    bot.client.channel.type = discord.ChannelType.public_thread
    bot.client.channel.guild = SimpleNamespace(id=22)
    bot.client.message.attachments = [
        SimpleNamespace(
            id=777 if failure != "removed" else 888,
            size=len(data),
            url="https://cdn.discordapp.com/attachments/555/777/file.bin?ex=0&hm=PRIVATE_SIGNED_URL",
        )
    ]
    path = tmp_path / "download"
    try:
        with caplog.at_level(logging.INFO, logger="httpx"):
            if failure:
                with pytest.raises(TransportError):
                    await bot.download("555/666/777", path)
                assert not path.exists()
            else:
                await bot.download("555/666/777", path)
                assert path.read_bytes() == data
        assert "PRIVATE_SIGNED_URL" not in caplog.text
        assert all("authorization" not in request.headers for request in requests)
        assert len(requests) == (0 if failure == "removed" else 1)
    finally:
        await bot.close()


@pytest.mark.parametrize(
    "content,mentions,accepted",
    [
        ("<@1569672394686070824> help", [1569672394686070824], True),
        ("<@!1569672394686070824> help", [1569672394686070824], True),
        ("@everyone", [], False),
        ("thanks", [1569672394686070824], False),
        ("<@1569672394686070824>", [], False),
        ("<@1570907156285358080>", [1570907156285358080], False),
    ],
)
def test_guild_thread_requires_explicit_resolved_mention(content, mentions, accepted):
    bot_id = 1569672394686070824
    message = SimpleNamespace(
        guild=SimpleNamespace(id=22),
        channel=SimpleNamespace(type=discord.ChannelType.public_thread, id=32),
        author=SimpleNamespace(bot=False, name="author", display_name="Commander"),
        type=discord.MessageType.reply,
        content=content,
        id=42,
        attachments=[],
        mentions=[SimpleNamespace(id=value) for value in mentions],
    )
    message.raw_mentions = discord.Message.raw_mentions.function(message)
    result = decode(uuid4(), message, bot_id=bot_id)
    assert bool(result) == accepted
    if accepted:
        assert not result.is_dm and result.dm_id == "32" and result.sender_handle == "author"
        assert result.mentioned_account_id == str(bot_id)
        message.webhook_id = 12
        assert decode(uuid4(), message, bot_id=bot_id) is None
