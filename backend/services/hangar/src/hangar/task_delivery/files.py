"""Materialize exact File Store bytes before accepting or invoking an attached input."""

import asyncio
import hashlib
import os
import tempfile
from pathlib import Path

import httpx
from wingman_wire.client import ServiceClient, ServiceMismatch
from wingman_wire.errors import ApiError


def verified(path, expected):
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as source:
            return hashlib.file_digest(source, "sha256").hexdigest() == expected
    except OSError:
        return False


class AttachmentCache:
    def __init__(self, settings, *, directory=None, transport=None):
        self.settings = settings
        self.directory = directory or (
            Path.home() / ".cache/wingman/hangar" / str(settings.node_id) / "attachment"
        )
        self.transport = transport

    async def materialize(self, attachments):
        manifest = [
            {"hash": item.hash, "filename": item.filename, "path": str(self.directory / item.hash)}
            for item in attachments
        ]
        missing = {}
        for item in manifest:
            if not await asyncio.to_thread(verified, Path(item["path"]), item["hash"]):
                missing[item["hash"]] = Path(item["path"])
        if not missing:
            return manifest
        if not self.settings.file_store_url:
            raise ApiError(
                503,
                "file_store_unavailable",
                "Configure File Store before receiving attachments",
                retryable=True,
            )
        try:
            await asyncio.to_thread(self.directory.mkdir, parents=True, exist_ok=True, mode=0o700)
            async with ServiceClient(
                self.settings.file_store_url,
                "file_store",
                ca_file=self.settings.tls.ca_file,
                allow_insecure_http=self.settings.allow_insecure_http,
                transport=self.transport,
            ) as peer:
                for expected, destination in missing.items():
                    await self._download(peer, expected, destination)
        except (httpx.HTTPError, ServiceMismatch, ValueError, OSError) as error:
            raise ApiError(
                503,
                "attachment_unavailable",
                "Attached bytes could not be retrieved and verified",
                retryable=True,
            ) from error
        return manifest

    async def _download(self, peer, expected, destination):
        descriptor, temporary = tempfile.mkstemp(prefix=".download-", dir=self.directory)
        temporary = Path(temporary)
        try:
            digest, length = hashlib.sha256(), 0
            with os.fdopen(descriptor, "wb") as output:
                async with peer.http.stream("GET", f"files/{expected}/content") as response:
                    response.raise_for_status()
                    if response.status_code != 200:
                        raise ValueError("File Store did not return the complete content")
                    advertised = response.headers.get("content-length")
                    async for chunk in response.aiter_bytes(65536):
                        digest.update(chunk)
                        length += len(chunk)
                        await asyncio.to_thread(output.write, chunk)
                if digest.hexdigest() != expected:
                    raise ValueError("The attached bytes do not match their content hash")
                if advertised is not None and length != int(advertised):
                    raise ValueError("The attached content length does not match")
                await asyncio.to_thread(output.flush)
                await asyncio.to_thread(os.fsync, output.fileno())
            await asyncio.to_thread(temporary.chmod, 0o400)
            await asyncio.to_thread(temporary.replace, destination)
        finally:
            temporary.unlink(missing_ok=True)
