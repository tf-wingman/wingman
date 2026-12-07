"""Bot API transport uses original DM payloads and reports uncertain writes without token leaks."""

import asyncio
import logging
from urllib.parse import parse_qs
from uuid import uuid4

import httpx
import pytest
from hangar.chat_adapter.telegram import Telegram
from hangar.chat_adapter.telegram.bot import decode
from hangar.chat_adapter.transport import TransportError, text_parts
from pydantic import SecretStr


def message(**fields):
    return {
        "update_id": 42,
        "message": {
            "message_id": 7,
            "chat": {"id": 9, "type": "private"},
            "from": {"id": 10, "username": "owner"},
            "text": "Exact message\n🛩",
            **fields,
        },
    }


def test_original_private_text_caption_and_file_identity():
    account_id = uuid4()
    original = decode(account_id, message())
    assert original.text == "Exact message\n🛩" and original.dm_id == "9"
    assert original.sender_handle == "owner" and original.message_id == "7"
    document = message(
        text="",
        caption="Review this file",
        document={
            "file_id": "opaque-id",
            "file_name": "contract.pdf",
        },
    )
    document["message"].pop("text")
    prepared = decode(account_id, document)
    assert prepared.text == "Review this file"
    assert prepared.attachments[0].model_dump() == {
        "filename": "contract.pdf",
        "remote_id": "opaque-id",
    }
    photo = decode(
        account_id,
        message(
            photo=[
                {"file_id": "small", "file_unique_id": "small-identity"},
                {"file_id": "large", "file_unique_id": "image-identity"},
            ]
        ),
    )
    assert photo.attachments[0].remote_id == "large"
    assert decode(account_id, {"edited_message": message()["message"]}) is None
    assert decode(account_id, message(chat={"id": 9, "type": "group"})) is None


async def test_poll_checkpoint_follows_accepted_original_and_ignores_edits():
    sent, accepted, checkpoints = [], [], []

    def handler(request):
        sent.append(parse_qs(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": [
                    message(),
                    {"update_id": 43, "edited_message": message()["message"]},
                ],
            },
        )

    async def accept(incoming):
        accepted.append(incoming)

    async def checkpoint(value):
        assert len(accepted) == 1
        checkpoints.append(value)
        if value == 44:
            raise asyncio.CancelledError

    bot = Telegram(
        SecretStr("123:PRIVATE_TOKEN"), account_id=uuid4(), transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(asyncio.CancelledError):
            await bot.listen(accept, cursor=40, checkpoint=checkpoint)
        assert sent[0]["offset"] == ["40"] and checkpoints == [43, 44]
        assert accepted[0].text == "Exact message\n🛩"
        checkpoints.clear()

        async def unavailable(incoming):
            raise RuntimeError("Original did not commit")

        with pytest.raises(RuntimeError):
            await bot.listen(unavailable, cursor=40, checkpoint=checkpoint)
        assert checkpoints == []
    finally:
        await bot.close()


async def test_identity_and_text_file_sends_use_exact_dm_and_never_log_bot_token(tmp_path, caplog):
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("getMe"):
            result = {"id": 123, "is_bot": True}
        else:
            result = {"message_id": 456}
        return httpx.Response(200, json={"ok": True, "result": result})

    path = tmp_path / "original.bin"
    path.write_bytes(b"Exact file bytes\x00")
    bot = Telegram(SecretStr("123:PRIVATE_TOKEN"), transport=httpx.MockTransport(handler))
    try:
        with caplog.at_level(logging.INFO, logger="httpx"):
            assert await bot.identity() == "123"
            assert await bot.send_text("original-dm", "Exact reply\n🛩") == "456"
            assert await bot.send_file("-11", path, "contract.bin", topic_id=45) == "456"
        assert "PRIVATE_TOKEN" not in caplog.text and "[redacted]" in caplog.text
        assert parse_qs(requests[1].content.decode()) == {
            "chat_id": ["original-dm"],
            "text": ["Exact reply\n🛩"],
        }
        assert b'filename="contract.bin"' in requests[2].content
        assert b"Exact file bytes\x00" in requests[2].content
        assert b"-11" in requests[2].content
        assert b'name="message_thread_id"\r\n\r\n45' in requests[2].content
    finally:
        await bot.close()


@pytest.mark.parametrize("failure", ["short", "timeout", "missing"])
async def test_partial_downloads_are_removed_and_retryable(tmp_path, failure):
    def handler(request):
        if request.url.path.endswith("getFile"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "file_path": "documents/file.pdf",
                        "file_size": 12,
                    },
                },
            )
        if failure == "timeout":
            raise httpx.ReadTimeout("PRIVATE_TOKEN in unsafe transport error", request=request)
        if failure == "missing":
            return httpx.Response(404)
        return httpx.Response(200, content=b"partial")

    path = tmp_path / "download"
    bot = Telegram(SecretStr("123:PRIVATE_TOKEN"), transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(TransportError) as error:
            await bot.download("opaque-file-id", path)
        assert error.value.retryable and not error.value.uncertain
        assert "PRIVATE_TOKEN" not in str(error.value)
        assert not path.exists()
    finally:
        await bot.close()


async def test_complete_download_keeps_exact_bytes(tmp_path):
    data = b"Complete file\x00\xff"

    def handler(request):
        if request.url.path.endswith("getFile"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "file_path": "documents/file.pdf",
                        "file_size": len(data),
                    },
                },
            )
        return httpx.Response(200, content=data)

    path = tmp_path / "download"
    bot = Telegram(SecretStr("123:PRIVATE_TOKEN"), transport=httpx.MockTransport(handler))
    try:
        await bot.download("file-id", path)
        assert path.read_bytes() == data
    finally:
        await bot.close()


@pytest.mark.parametrize("failure", ["connect", "lost_reply", "rate_limit", "malformed"])
async def test_send_failures_distinguish_uncertainty_from_safe_retry(failure):
    def handler(request):
        if failure == "connect":
            raise httpx.ConnectError("PRIVATE_TOKEN", request=request)
        if failure == "lost_reply":
            raise httpx.ReadError("PRIVATE_TOKEN", request=request)
        if failure == "malformed":
            return httpx.Response(200, content=b"not-json")
        return httpx.Response(
            429, json={"ok": False, "error_code": 429, "parameters": {"retry_after": 5}}
        )

    bot = Telegram(SecretStr("123:PRIVATE_TOKEN"), transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(TransportError) as error:
            await bot.send_text("dm", "reply")
        assert error.value.uncertain == (failure in ("lost_reply", "malformed"))
        assert error.value.retryable
        assert "PRIVATE_TOKEN" not in str(error.value)
        if failure == "rate_limit":
            assert error.value.retry_after == 5
    finally:
        await bot.close()


def test_long_replies_split_without_losing_characters_or_exceeding_utf16_limits():
    original = "start🛩" * 900 + "\nend"
    parts = text_parts(original, 2000)
    assert "".join(parts) == original
    assert all(0 < len(part.encode("utf-16-le")) // 2 <= 2000 for part in parts)


def test_explicit_caption_mention_uses_utf16_and_keeps_group_topic():
    account = uuid4()
    update = message(
        chat={"type": "supergroup", "id": -10022},
        caption="🛩 @WiNgBoT check this",
        caption_entities=[{"type": "mention", "offset": 3, "length": 8}],
        document={"file_id": "opaque", "file_name": "notes.txt"},
        is_topic_message=True,
        message_thread_id=51,
    )
    del update["message"]["text"]

    def parse():
        return decode(account, update, bot_id=12, usernames={"@wingbot"})

    original = parse()
    assert (original.dm_id, original.topic_id, original.mentioned_account_id) == (
        "-10022",
        51,
        "12",
    )
    assert not original.is_dm and original.attachments[0].remote_id == "opaque"
    update["message"]["caption_entities"] = [{"type": "text_mention", "user": {"id": 13}}]
    assert parse() is None
    update["message"]["caption_entities"][0]["user"]["id"] = 12
    assert parse() is not None
    update["message"]["sender_chat"] = {"id": -9}
    assert parse() is None
