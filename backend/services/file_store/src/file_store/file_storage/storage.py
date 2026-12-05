"""Bounded upload staging and atomic disk/S3 publication."""

import asyncio
import hashlib
import os
import re
import tempfile
import time
from collections.abc import AsyncIterable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from wingman_wire.errors import ApiError

CHUNK_SIZE = 65536


async def disk_io(function, *args):
    operation = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(operation)
    except asyncio.CancelledError:
        await operation
        raise


def validate_hash(value: str) -> str:
    if re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("Expected lowercase SHA-256 hash")
    return value


def digest_file(stream: BinaryIO) -> str:
    checksum = hashlib.sha256()
    while chunk := stream.read(CHUNK_SIZE):
        checksum.update(chunk)
    return checksum.hexdigest()


@dataclass
class StagedUpload:
    path: Path
    bytes: int
    prefix: bytes


async def stage_upload(
    chunks: AsyncIterable[bytes],
    directory: Path,
    claimed_hash: str,
    content_length: int | None,
) -> StagedUpload:
    validate_hash(claimed_hash)
    descriptor, name = tempfile.mkstemp(prefix="upload-", dir=directory)
    path = Path(name)
    digest = hashlib.sha256()
    size = 0
    prefix = bytearray()
    try:
        with os.fdopen(descriptor, "wb") as target:
            async for chunk in chunks:
                for start in range(0, len(chunk), CHUNK_SIZE):
                    part = chunk[start : start + CHUNK_SIZE]
                    digest.update(part)
                    size += len(part)
                    if len(prefix) < 4096:
                        prefix.extend(part[: 4096 - len(prefix)])
                    await disk_io(target.write, part)
            await disk_io(target.flush)
            await disk_io(os.fsync, target.fileno())
        if content_length is not None and size != content_length:
            raise ApiError(422, "length_mismatch", "Upload length differs from Content-Length")
        if digest.hexdigest() != claimed_hash:
            raise ApiError(422, "checksum_mismatch", "Upload bytes do not match the SHA-256 hash")
        return StagedUpload(path, size, bytes(prefix))
    except BaseException:
        path.unlink(missing_ok=True)
        raise


class Storage(Protocol):
    def publish(self, upload: StagedUpload, hash: str) -> bool: ...
    def open(self, hash: str) -> BinaryIO: ...
    def size(self, hash: str) -> int: ...
    def locator(self, hash: str) -> str: ...


class DiskStorage:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    def path(self, hash: str) -> Path:
        validate_hash(hash)
        return self.directory / hash[:2] / hash

    def publish(self, upload: StagedUpload, hash: str) -> bool:
        target = self.path(hash)
        target.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            os.link(upload.path, target)
        except FileExistsError:
            with target.open("rb") as existing:
                if digest_file(existing) != hash:
                    raise OSError("Stored original failed its integrity check") from None
            return False
        directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return True

    def open(self, hash: str) -> BinaryIO:
        return self.path(hash).open("rb")

    def size(self, hash: str) -> int:
        return self.path(hash).stat().st_size

    def locator(self, hash: str) -> str:
        return f"{hash[:2]}/{hash}"


def sweep_staging(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    cutoff = time.time() - 3600
    for path in directory.glob("upload-*"):
        if path.is_file() and path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
