"""Native gateway reception with single-attempt HTTP message writes."""

import asyncio
import hashlib
import json
from urllib.parse import urlsplit

import discord
import httpx
from pydantic import SecretStr

from hangar.chat_adapter.inbox import Incoming, RemoteAttachment
from hangar.chat_adapter.transport import TransportError, protect_platform_logs


def decode(account_id, message, *, bot_id=None):
    if message.author.bot or getattr(message, "webhook_id", None):
        return None
    is_dm = message.channel.type == discord.ChannelType.private
    if not is_dm and (
        not getattr(message, "guild", None)
        or message.type not in (discord.MessageType.default, discord.MessageType.reply)
        or bot_id not in message.raw_mentions
        or not any(user.id == bot_id for user in message.mentions)
    ):
        return None
    return Incoming(
        account_id=account_id,
        message_id=str(message.id),
        dm_id=str(message.channel.id),
        is_dm=is_dm,
        mentioned_account_id=None if is_dm else str(bot_id),
        sender_handle=message.author.name,
        text=message.content,
        attachments=[
            RemoteAttachment(
                filename=file.filename,
                remote_id=f"{message.channel.id}/{message.id}/{file.id}",
            )
            for file in message.attachments
        ],
    )


class Gateway(discord.Client):
    def __init__(self, adapter):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = True
        intents.dm_messages = True
        super().__init__(intents=intents, max_messages=None)
        self.adapter = adapter

    async def on_ready(self):
        self.adapter.connected.set()

    async def on_resumed(self):
        self.adapter.connected.set()

    async def on_disconnect(self):
        self.adapter.connected.clear()

    async def on_message(self, message):
        if incoming := decode(
            self.adapter.account_id, message, bot_id=self.user.id if self.user else None
        ):
            if accept := getattr(self.adapter, "accept", None):
                await accept(incoming)
            else:
                self.adapter.messages.put_nowait(incoming)


class Discord:
    def __init__(
        self, token: SecretStr, *, account_id=None, transport=None, client_factory=Gateway
    ):
        self.token, self.account_id = token, account_id
        self.connected = asyncio.Event()
        self.messages = asyncio.Queue()
        self.accept = None
        self.client = client_factory(self)
        self.http = httpx.AsyncClient(
            base_url="https://discord.com/api/v10/",
            timeout=40,
            follow_redirects=False,
            headers={"Authorization": f"Bot {token.get_secret_value()}"},
            transport=transport,
        )
        # CDN requests must never carry the Bot Authorization header.
        self.files = httpx.AsyncClient(timeout=40, follow_redirects=False, transport=transport)
        protect_platform_logs()

    async def identity(self):
        try:
            await self.client.login(self.token.get_secret_value())
        except discord.LoginFailure:
            raise TransportError("platform_credentials_invalid") from None
        except discord.HTTPException, OSError:
            raise TransportError("platform_unreachable", retryable=True) from None
        if not self.client.user or not self.client.user.bot:
            raise TransportError("platform_account_mismatch")
        return str(self.client.user.id)

    async def listen(self, accept, **kwargs):
        self.accept = accept

        async def consume():
            while True:
                await accept(await self.messages.get())

        gateway = asyncio.create_task(self.client.connect(reconnect=True))
        receiver = asyncio.create_task(consume())
        try:
            await asyncio.wait({gateway, receiver}, return_when=asyncio.FIRST_COMPLETED)
            if receiver.done():
                await receiver
            try:
                await gateway
            except Exception:
                raise TransportError("platform_disconnected", retryable=True) from None
            raise TransportError("platform_disconnected", retryable=True)
        finally:
            self.accept = None
            for task in (gateway, receiver):
                task.cancel()
            await asyncio.gather(gateway, receiver, return_exceptions=True)

    async def download(self, remote_id, path):
        try:
            channel_id, message_id, attachment_id = map(int, remote_id.split("/"))
        except ValueError:
            raise TransportError("platform_file_unavailable") from None
        try:
            channel = await self.client.fetch_channel(channel_id)
            if channel.type != discord.ChannelType.private and not getattr(channel, "guild", None):
                raise TransportError("platform_file_unavailable")
            message = await channel.fetch_message(message_id)
            attachment = next(
                (file for file in message.attachments if file.id == attachment_id), None
            )
            if attachment is None or urlsplit(attachment.url).scheme != "https":
                raise TransportError("platform_file_unavailable")
            with path.open("wb") as output:
                count = 0
                async with self.files.stream("GET", attachment.url) as response:
                    if response.status_code != 200:
                        raise TransportError("platform_file_unavailable", retryable=True)
                    async for part in response.aiter_bytes(65536):
                        count += len(part)
                        await asyncio.to_thread(output.write, part)
                    advertised = response.headers.get("content-length")
                if count != attachment.size or (
                    advertised is not None and count != int(advertised)
                ):
                    raise TransportError("platform_file_incomplete", retryable=True)
        except discord.NotFound, discord.Forbidden:
            path.unlink(missing_ok=True)
            raise TransportError("platform_file_unavailable") from None
        except discord.HTTPException, httpx.HTTPError, ValueError:
            path.unlink(missing_ok=True)
            raise TransportError("platform_file_unavailable", retryable=True) from None
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    async def post(self, dm_id, payload, *, path=None, filename=None, request_id=None):
        if not str(dm_id).isdigit():
            raise TransportError("invalid_chat_destination")
        payload["allowed_mentions"] = {"parse": []}
        if request_id is not None:
            payload["nonce"] = hashlib.sha256(str(request_id).encode()).hexdigest()[:25]
            payload["enforce_nonce"] = True
        try:
            if path:
                payload["attachments"] = [{"id": 0, "filename": filename}]
                with path.open("rb") as source:
                    response = await self.http.post(
                        f"channels/{dm_id}/messages",
                        data={"payload_json": json.dumps(payload)},
                        files={"files[0]": (filename, source)},
                    )
            else:
                response = await self.http.post(f"channels/{dm_id}/messages", json=payload)
            body = response.json()
            if response.status_code >= 400:
                raise TransportError(
                    "platform_rate_limited" if response.status_code == 429 else "platform_rejected",
                    retryable=response.status_code == 429 or response.status_code >= 500,
                    uncertain=response.status_code >= 500,
                    retry_after=body.get("retry_after") if isinstance(body, dict) else None,
                )
            value = body.get("id") if isinstance(body, dict) else None
            if not 200 <= response.status_code < 300 or not value or not str(value).isdigit():
                raise ValueError("Invalid message receipt")
            return str(value)
        except httpx.ConnectError, httpx.ConnectTimeout:
            raise TransportError("platform_unreachable", retryable=True) from None
        except httpx.HTTPError:
            raise TransportError(
                "platform_reply_unconfirmed", retryable=True, uncertain=True
            ) from None
        except ValueError, TypeError:
            raise TransportError("platform_invalid_reply", uncertain=True) from None

    async def send_text(self, dm_id, text, *, request_id=None, topic_id=None):
        if topic_id is not None:
            raise TransportError("invalid_chat_destination")
        return await self.post(dm_id, {"content": text}, request_id=request_id)

    async def send_file(self, dm_id, path, filename, *, request_id=None, topic_id=None):
        if topic_id is not None:
            raise TransportError("invalid_chat_destination")
        return await self.post(dm_id, {}, path=path, filename=filename, request_id=request_id)

    async def close(self):
        self.connected.clear()
        await asyncio.gather(self.client.close(), self.http.aclose(), self.files.aclose())
