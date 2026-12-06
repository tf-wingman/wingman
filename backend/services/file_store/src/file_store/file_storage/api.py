"""File Store's upload and read-only catalog HTTP boundary."""

import asyncio
import re
import tempfile
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import Field, model_validator
from wingman_wire.database import fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.http import representation
from wingman_wire.models import CommanderView, Hash, Page, WireModel
from wingman_wire.paging import Snapshots

from file_store.file_storage.catalog import Catalog
from file_store.file_storage.preview import MAX_PIXELS, preview
from file_store.file_storage.s3 import S3Storage
from file_store.file_storage.storage import (
    CHUNK_SIZE,
    DiskStorage,
    disk_io,
    stage_upload,
    sweep_staging,
)


class UploadResult(WireModel):
    hash: Hash
    algorithm: Literal["sha256"]
    bytes: int
    availability: Literal["available"]


class FileItem(WireModel):
    hash: Hash
    display_name: str
    alias_count: int
    media_type: str
    bytes: int
    first_stored_at: datetime
    availability: Literal["available", "unavailable"]


class FileDetail(FileItem):
    algorithm: Literal["sha256"]
    display_context: str | None
    preview: dict


class PreviewLimits(WireModel):
    bytes: int
    pixels: int


class PreviewResult(WireModel):
    kind: Literal["text", "raster", "metadata"]
    state: Literal["ready", "unsupported", "oversized", "invalid_content", "invalid_encoding"]
    media_type: str
    truncated: bool
    encoding: str | None
    limits: PreviewLimits
    text: str | None = None
    data_base64: str | None = None
    width: int | None = None
    height: int | None = None


class FileFilters(WireModel):
    hash_prefix: str | None = Field(default=None, pattern=r"^[0-9a-f]{0,64}$")
    name: str | None = Field(default=None, max_length=1024)
    media_type: str | None = None
    availability: Literal["available", "unavailable"] | None = None
    stored_from: datetime | None = None
    stored_until: datetime | None = None
    sort: Literal["first_stored_at", "-first_stored_at", "bytes", "-bytes"] = "-first_stored_at"
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def valid_time_range(self):
        for instant in (self.stored_from, self.stored_until):
            if instant is not None and instant.tzinfo is None:
                raise ValueError("Time filters require a timezone")
        if self.stored_from and self.stored_until and self.stored_from >= self.stored_until:
            raise ValueError("stored_from must precede stored_until")
        return self


def download_name(filename: str) -> str:
    basename = re.split(r"[/\\]", filename)[-1]
    cleaned = "".join(
        character for character in basename if ord(character) >= 32 and ord(character) != 127
    )
    return cleaned if cleaned not in ("", ".", "..") else "download"


def disposition(filename: str) -> str:
    filename = download_name(filename)
    fallback = filename.encode("ascii", "replace").decode().replace('"', "_")
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = app.state.settings
    storage_config = settings.storage
    if storage_config is None:
        raise ValueError("File Store requires a storage section")
    if storage_config.backend == "disk":
        if storage_config.directory is None:
            raise ValueError("Disk storage requires a directory")
        storage = await disk_io(DiskStorage, storage_config.directory)
        staging = storage.directory / ".staging"
    else:
        storage = await disk_io(S3Storage, storage_config)
        staging = (
            storage_config.directory
            or Path(tempfile.gettempdir()) / f"wingman-file-store-{settings.deployment_id}"
        ) / ".staging"
    await disk_io(sweep_staging, staging)
    catalog = Catalog(app.state.database, storage)
    await catalog.reconcile_aliases()
    app.state.catalog = catalog
    app.state.staging = staging

    async def maintain():
        while True:
            await asyncio.sleep(10)
            await catalog.reconcile_aliases()
            await disk_io(sweep_staging, staging)

    worker = asyncio.create_task(maintain(), name="file-store-alias-reconciliation")
    app.state.supervisors.append(worker)
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


def configure(app: FastAPI):
    app.state.capabilities.extend(
        ["file_catalog", "file_upload", "file_preview", "file_download", "commander"]
    )
    router = APIRouter(prefix=app.state.settings.api_prefix)

    async def storage_error(request, error):
        body = ApiError(
            503, "storage_unavailable", "Storage operation is unavailable", retryable=True
        )
        return JSONResponse(body.body.model_dump(mode="json"), status_code=503)

    for exception in (OSError, BotoCoreError, ClientError):
        app.add_exception_handler(exception, storage_error)

    @router.put(
        "/files/{hash}/content",
        response_model=UploadResult,
        responses={201: {"model": UploadResult}},
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                },
            }
        },
    )
    async def upload(hash: Hash, request: Request):
        length = request.headers.get("content-length")
        try:
            length = int(length) if length is not None else None
            if length is not None and length < 0:
                raise ValueError("Negative length")
        except ValueError as error:
            raise ApiError(422, "invalid_length", "Invalid Content-Length") from error
        staged = await stage_upload(request.stream(), app.state.staging, hash, length)
        try:
            status, body = await app.state.catalog.publish(
                staged, hash, request.headers.get("content-type")
            )
        finally:
            staged.path.unlink(missing_ok=True)
        return representation(request, body, status=status, etag=f'"{hash}"')

    @router.head("/files/{hash}/content")
    async def exists(hash: Hash):
        row = await app.state.catalog.get(hash)
        await app.state.catalog.ensure_available(row)
        return Response(headers={"Content-Length": str(row["bytes"]), "ETag": f'"{hash}"'})

    @router.get("/files", response_model=Page[FileItem])
    async def files(request: Request, filters: Annotated[FileFilters, Query()]):
        query = filters.model_dump(exclude={"limit", "cursor"})
        db = app.state.database
        async with db.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if filters.cursor else await app.state.catalog.list(connection, query)
            body = await Snapshots(db).page(
                connection, query, rows, cursor=filters.cursor, limit=filters.limit
            )
        tag = fingerprint([query, filters.limit, filters.cursor, rows])
        return representation(request, body, etag=f'"{tag}"')

    @router.get("/files/{hash}", response_model=FileDetail)
    async def detail(hash: Hash, request: Request, filename: str | None = None):
        row = await app.state.catalog.get(hash)
        media = row["media_type"]
        kinds = ["text"] if media == "text/plain" else []
        if media in ("image/png", "image/jpeg", "image/gif", "image/webp"):
            kinds = ["raster"]
        body = row | {
            "algorithm": "sha256",
            "display_context": filename,
            "preview": {
                "kinds": kinds,
                "max_bytes": app.state.settings.preview_byte_cap,
                "max_pixels": MAX_PIXELS,
                "state": "available" if kinds else "metadata",
            },
        }
        return representation(request, body)

    @router.get("/files/{hash}/names", response_model=Page[dict[str, str]])
    async def names(
        hash: Hash,
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        cursor: str | None = None,
    ):
        await app.state.catalog.get(hash)
        db = app.state.database
        async with db.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if cursor else await app.state.catalog.names(connection, hash)
            body = await Snapshots(db).page(
                connection, {"names_for": hash}, rows, cursor=cursor, limit=limit
            )
        tag = fingerprint([hash, limit, cursor, rows])
        return representation(request, body, etag=f'"{tag}"')

    @router.get("/files/{hash}/preview", response_model=PreviewResult)
    async def file_preview(
        hash: Hash, request: Request, kind: Literal["text", "raster"] | None = None
    ):
        row = await app.state.catalog.get(hash)
        stream = await app.state.catalog.open(row)
        try:
            body = await disk_io(
                preview,
                stream,
                row["media_type"],
                row["bytes"],
                app.state.settings.preview_byte_cap,
                kind,
            )
        finally:
            await disk_io(stream.close)
        return representation(request, body)

    @router.get("/files/{hash}/content")
    async def content(hash: Hash, request: Request, filename: str | None = None):
        row = await app.state.catalog.get(hash)
        stream = await app.state.catalog.open(row)
        headers = {
            "Content-Length": str(row["bytes"]),
            "ETag": f'"{hash}"',
            "X-Content-Hash": hash,
            "X-Hash-Algorithm": "sha256",
            "Content-Disposition": disposition(filename or row["display_name"]),
            "X-Content-Type-Options": "nosniff",
        }
        if request.headers.get("if-none-match") == f'"{hash}"':
            await disk_io(stream.close)
            return Response(status_code=304, headers={"ETag": f'"{hash}"'})

        async def original():
            try:
                while data := await disk_io(stream.read, CHUNK_SIZE):
                    yield data
            finally:
                await disk_io(stream.close)

        return StreamingResponse(original(), media_type=row["media_type"], headers=headers)

    @router.get("/commander", response_model=CommanderView)
    async def commander(request: Request):
        body = await app.state.catalog.metrics()
        body |= {
            "commander": {"label": "Commander"},
            "deployment": {
                "id": app.state.settings.deployment_id,
                "label": app.state.settings.deployment_label,
            },
        }
        return representation(request, body)

    app.include_router(router)
