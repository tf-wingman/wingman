"""Download platform files completely, deduplicate by checksum and publish through File Store."""

import asyncio
import hashlib
import mimetypes
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from wingman_wire.client import ServiceClient, ServiceMismatch
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment

from hangar.chat_adapter.inbox import store_attachment
from hangar.chat_adapter.transport import TransportError


def checksum(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


async def chunks(path):
    with path.open("rb") as source:
        while part := await asyncio.to_thread(source.read, 65536):
            yield part


class Transfer:
    def __init__(self, database, settings, files, *, transport=None):
        self.database, self.settings, self.files = database, settings, files
        self.transport = transport

    async def publish(self, path, filename):
        digest = await asyncio.to_thread(checksum, path)
        length = path.stat().st_size
        if not self.settings.file_store_url:
            raise TransportError("file_store_unavailable", retryable=True)
        async with ServiceClient(
            self.settings.file_store_url,
            "file_store",
            ca_file=self.settings.tls.ca_file,
            allow_insecure_http=self.settings.allow_insecure_http,
            transport=self.transport,
        ) as peer:
            existing = await peer.http.head(f"files/{digest}/content")
            if existing.status_code == 200:
                if (
                    existing.headers.get("etag") != f'"{digest}"'
                    or int(existing.headers.get("content-length", "-1")) != length
                ):
                    raise ValueError("File Store returned another object")
            elif existing.status_code in (404, 503):
                result = await peer.http.put(
                    f"files/{digest}/content",
                    content=chunks(path),
                    headers={
                        "Content-Length": str(length),
                        "Content-Type": mimetypes.guess_type(filename)[0]
                        or "application/octet-stream",
                    },
                )
                result.raise_for_status()
                body = result.json()
                if (
                    not isinstance(body, dict)
                    or result.status_code not in (200, 201)
                    or body.get("hash") != digest
                    or body.get("bytes") != length
                    or body.get("availability") != "available"
                ):
                    raise ValueError("File Store did not confirm the complete original")
            else:
                existing.raise_for_status()
                raise ValueError("File Store returned an unexpected existence response")
        return Attachment(hash=digest, filename=filename)

    async def process(self, message_id, adapter):
        async with self.database.transaction() as connection:
            claimed = await (
                await connection.execute(
                    "UPDATE hangar.inbound_delivery d SET last_attempt_at=clock_timestamp(),"
                    "retry_at=clock_timestamp()+interval '60 seconds',"
                    "attempt_count=attempt_count+1,"
                    "updated_at=clock_timestamp() FROM hangar.inbound_message m "
                    "JOIN hangar.agent_instance a ON a.id=m.instance_id WHERE d.message_id=m.id "
                    "AND m.id=%s AND a.node_id=%s AND d.state_id=1 "
                    "AND (d.retry_at IS NULL OR d.retry_at<=clock_timestamp()) RETURNING d.id",
                    (message_id, self.settings.node_id),
                )
            ).fetchone()
            if not claimed:
                return
            pending = await (
                await connection.execute(
                    "SELECT a.* FROM hangar.inbound_attachment a "
                    "LEFT JOIN hangar.file_in_inbound_attachment f ON f.inbound_attachment_id=a.id "
                    "WHERE a.message_id=%s AND f.id IS NULL ORDER BY a.position",
                    (message_id,),
                )
            ).fetchall()
        try:
            with TemporaryDirectory(prefix="wingman-chat-") as temporary:
                for source in pending:
                    path = Path(temporary) / "original"
                    await adapter.download(source["remote_id"], path)
                    attachment = await self.publish(path, source["filename"])
                    await store_attachment(
                        self.database, self.files, message_id, source["position"], attachment
                    )
                    path.unlink(missing_ok=True)
        except TransportError as error:
            await self.failed(
                message_id, error.code, retryable=error.retryable, delay=error.retry_after
            )
            return
        except ApiError as error:
            await self.failed(message_id, error.body.code, retryable=error.body.retryable)
            return
        except httpx.HTTPError, ServiceMismatch, ValueError, OSError:
            await self.failed(message_id, "file_transfer_unavailable", retryable=True)
            return
        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.inbound_delivery SET retry_at=NULL,error_code=NULL,"
                "updated_at=clock_timestamp() WHERE message_id=%s AND state_id IN (2,3)",
                (message_id,),
            )

    async def failed(self, message_id, code, *, retryable, delay=None):
        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.inbound_delivery SET state_id=%s,error_code=%s,"
                "retry_at=CASE WHEN %s THEN clock_timestamp()+%s*interval '1 second' END,"
                "updated_at=clock_timestamp() WHERE message_id=%s AND state_id=1",
                (1 if retryable else 4, code, retryable, max(2, delay or 0), message_id),
            )
