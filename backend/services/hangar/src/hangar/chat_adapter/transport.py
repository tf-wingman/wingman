"""Platform adapters expose safe failures and file operations to the shared delivery worker."""

from pathlib import Path
from typing import Protocol
from uuid import UUID


class TransportError(Exception):
    def __init__(self, code, *, retryable=False, uncertain=False, retry_after=None):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.uncertain = uncertain
        self.retry_after = retry_after


class Transport(Protocol):
    account_id: UUID | None

    async def identity(self) -> str: ...
    async def download(self, remote_id: str, path: Path) -> None: ...
    async def send_text(self, dm_id: str, text: str) -> str: ...
    async def send_file(self, dm_id: str, path: Path, filename: str) -> str: ...
    async def close(self) -> None: ...


def text_parts(text, maximum):
    """Split by UTF-16 units so non-BMP characters cannot exceed a platform's limit."""
    chunks, current, size = [], [], 0
    for char in text:
        width = 2 if ord(char) > 0xFFFF else 1
        if size + width > maximum:
            chunks.append("".join(current))
            current, size = [], 0
        current.append(char)
        size += width
    if current:
        chunks.append("".join(current))
    return chunks
