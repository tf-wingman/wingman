"""Telegram chat text and files over the Bot API."""

import asyncio
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from hangar.chat_adapter.inbox import Incoming, RemoteAttachment
from hangar.chat_adapter.transport import TransportError, protect_platform_logs


def sent_id(result):
    value = result.get("message_id") if isinstance(result, dict) else None
    if type(value) is not int or value <= 0:
        raise TransportError("platform_invalid_reply", uncertain=True)
    return str(value)


def mentions_bot(message, bot_id, usernames):
    text = message.get("text", message.get("caption", "")).encode("utf-16-le")
    for entity in message.get("entities", message.get("caption_entities", [])):
        if entity["type"] == "text_mention" and entity["user"]["id"] == bot_id:
            return True
        if entity["type"] == "mention":
            start = entity["offset"] * 2
            end = start + entity["length"] * 2
            handle = text[start:end].decode("utf-16-le")
            if handle.lower() in usernames:
                return True
    return False


def decode(account_id, update, *, bot_id=None, usernames=()):
    message = update.get("message")
    if not message:
        return None
    is_dm = message["chat"]["type"] == "private"
    if not is_dm and (
        message["chat"]["type"] not in ("group", "supergroup")
        or message.get("sender_chat")
        or message.get("forward_origin")
        or message.get("is_automatic_forward")
        or not bot_id
        or not mentions_bot(message, bot_id, usernames)
    ):
        return None
    author = message.get("from") or {}
    if author.get("is_bot") or not author.get("id"):
        return None
    attachments = []
    for kind in ("document", "animation", "video", "audio", "voice", "video_note"):
        if item := message.get(kind):
            attachments.append(
                RemoteAttachment(
                    filename=item.get("file_name")
                    or f"{kind}-{item.get('file_unique_id', item['file_id'])}",
                    remote_id=item["file_id"],
                )
            )
            break
    if not attachments and message.get("photo"):
        item = message["photo"][-1]
        attachments.append(
            RemoteAttachment(
                filename=f"photo-{item.get('file_unique_id', item['file_id'])}.jpg",
                remote_id=item["file_id"],
            )
        )
    return Incoming(
        account_id=account_id,
        message_id=str(message["message_id"]),
        dm_id=str(message["chat"]["id"]),
        is_dm=is_dm,
        mentioned_account_id=None if is_dm else str(bot_id),
        topic_id=message["message_thread_id"]
        if not is_dm and message.get("is_topic_message")
        else None,
        sender_handle=author.get("username") or str(author["id"]),
        text=message.get("text", message.get("caption", "")),
        attachments=attachments,
    )


class Telegram:
    def __init__(self, token: SecretStr, *, account_id=None, transport=None):
        self.token, self.account_id = token, account_id
        self.bot_id = None
        self.usernames = set()
        self.connected = asyncio.Event()
        self.http = httpx.AsyncClient(
            base_url="https://api.telegram.org",
            timeout=40,
            transport=transport,
            follow_redirects=False,
        )
        protect_platform_logs()

    async def call(self, method, *, data=None, files=None, writing=False):
        url = f"/bot{quote(self.token.get_secret_value(), safe=':')}/{method}"
        try:
            response = await self.http.post(url, data=data, files=files)
            body = response.json()
            if not isinstance(body, dict):
                raise ValueError("Invalid Bot API response")
            if response.status_code == 200 and body.get("ok") is True:
                return body["result"]
            status = body.get("error_code", response.status_code)
            raise TransportError(
                "platform_rate_limited" if status == 429 else "platform_rejected",
                retryable=status == 429 or status >= 500,
                uncertain=writing and status >= 500,
                retry_after=(body.get("parameters") or {}).get("retry_after"),
            )
        except httpx.ConnectError, httpx.ConnectTimeout:
            raise TransportError("platform_unreachable", retryable=True) from None
        except httpx.HTTPError:
            raise TransportError(
                "platform_reply_unconfirmed", retryable=True, uncertain=writing
            ) from None
        except ValueError, KeyError, TypeError:
            raise TransportError(
                "platform_invalid_reply", retryable=True, uncertain=writing
            ) from None

    async def identity(self):
        result = await self.call("getMe")
        if not isinstance(result, dict) or not result.get("is_bot") or not result.get("id"):
            raise TransportError("platform_account_mismatch")
        self.bot_id = result["id"]
        self.usernames = {
            "@" + name.lower()
            for name in [result.get("username"), *result.get("active_usernames", [])]
            if name
        }
        return str(self.bot_id)

    async def listen(self, accept, *, cursor=None, checkpoint=None):
        while True:
            data = {"timeout": 25, "allowed_updates": '["message"]'}
            if cursor is not None:
                data["offset"] = cursor
            updates = await self.call("getUpdates", data=data)
            if not isinstance(updates, list):
                raise TransportError("platform_invalid_reply", retryable=True)
            self.connected.set()
            receipts = []
            try:
                for update in updates:
                    message = decode(
                        self.account_id, update, bot_id=self.bot_id, usernames=self.usernames
                    )
                    pending = asyncio.ensure_future(accept(message)) if message else None
                    receipts.append((int(update["update_id"]) + 1, pending))
                for following, pending in receipts:
                    if pending:
                        await pending
                    # Advance only after this original committed or was deliberately ignored.
                    if checkpoint:
                        await checkpoint(following)
                    cursor = following
            finally:
                for _, pending in receipts:
                    if pending and not pending.done():
                        pending.cancel()
                await asyncio.gather(
                    *[pending for _, pending in receipts if pending], return_exceptions=True
                )
            await asyncio.sleep(0)

    async def download(self, remote_id, path):
        result = await self.call("getFile", data={"file_id": remote_id})
        name = result.get("file_path") if isinstance(result, dict) else None
        if not name or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts:
            raise TransportError("platform_file_unavailable", retryable=True)
        url = f"/file/bot{quote(self.token.get_secret_value(), safe=':')}/{quote(name, safe='/')}"
        try:
            with path.open("wb") as output:
                count = 0
                async with self.http.stream("GET", url) as response:
                    if response.status_code != 200:
                        raise TransportError("platform_file_unavailable", retryable=True)
                    async for part in response.aiter_bytes(65536):
                        count += len(part)
                        await asyncio.to_thread(output.write, part)
                    advertised = response.headers.get("content-length")
                if (advertised is not None and count != int(advertised)) or (
                    result.get("file_size") is not None and count != result["file_size"]
                ):
                    raise TransportError("platform_file_incomplete", retryable=True)
        except httpx.HTTPError, ValueError:
            path.unlink(missing_ok=True)
            raise TransportError("platform_file_unavailable", retryable=True) from None
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    async def send_text(self, dm_id, text, *, request_id=None, topic_id=None):
        data = {"chat_id": dm_id, "text": text}
        if topic_id is not None:
            data["message_thread_id"] = topic_id
        result = await self.call("sendMessage", data=data, writing=True)
        return sent_id(result)

    async def send_file(self, dm_id, path, filename, *, request_id=None, topic_id=None):
        data = {"chat_id": dm_id}
        if topic_id is not None:
            data["message_thread_id"] = topic_id
        with path.open("rb") as source:
            result = await self.call(
                "sendDocument",
                data=data,
                files={"document": (filename, source)},
                writing=True,
            )
        return sent_id(result)

    async def close(self):
        self.connected.clear()
        await self.http.aclose()
