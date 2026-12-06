"""Inspect Project/Shared indexes and edit library metadata through Formation's owner API."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from pydantic import Field
from wingman_wire.http import representation
from wingman_wire.models import Page, WireModel
from wingman_wire.paging import Snapshots

from formation.library import read
from formation.library.commands import write
from formation.library.models import (
    AddDocument,
    DocumentItem,
    DocumentRemoved,
    DocumentView,
    DocumentWritten,
    EditDocument,
    IndexView,
    LibraryCommand,
    LibraryView,
)


class DocumentQuery(WireModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None


def configure(app):
    router = APIRouter(prefix=app.state.settings.api_prefix)
    app.state.capabilities.append("library")

    def documents_url(request, library_id):
        return str(request.url_for("library_documents", library_id=library_id))

    async def metadata(request, **selector):
        async with app.state.database.transaction() as connection:
            row = await read.library(connection, **selector)
        result = LibraryView(
            id=row["id"],
            project_id=row["project_id"],
            revision=row["revision"],
            documents_url=documents_url(request, row["id"]),
        )
        return representation(request, result, etag=read.etag(row["id"], row["revision"]))

    @router.get("/projects/{project_id}/library", response_model=LibraryView)
    async def project_library(project_id: UUID, request: Request):
        return await metadata(request, project_id=project_id)

    @router.get("/libraries/shared", response_model=LibraryView)
    async def shared_library(request: Request):
        return await metadata(request, shared=True)

    @router.get("/libraries/{library_id}", response_model=LibraryView)
    async def library(library_id: UUID, request: Request):
        return await metadata(request, library_id=library_id)

    @router.get("/libraries/{library_id}/index", response_model=IndexView)
    async def index(library_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            row = await read.library(connection, library_id=library_id)
            documents = await read.documents(connection, library_id)
        result = IndexView(
            revision=row["revision"],
            markdown=read.markdown(documents, documents_url(request, library_id)),
        )
        return representation(request, result, etag=read.etag(library_id, row["revision"]))

    @router.get(
        "/libraries/{library_id}/documents",
        response_model=Page[DocumentItem],
        name="library_documents",
    )
    async def documents(
        library_id: UUID, request: Request, query: Annotated[DocumentQuery, Query()]
    ):
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            await read.library(connection, library_id=library_id)
            rows = None if query.cursor else await read.documents(connection, library_id)
            body = await Snapshots(app.state.database).page(
                connection,
                {"library_id": str(library_id)},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, Page[DocumentItem].model_validate(body))

    @router.get("/libraries/{library_id}/documents/{document_id}", response_model=DocumentView)
    async def document(
        library_id: UUID,
        document_id: UUID,
        request: Request,
        revision: Annotated[int | None, Query(ge=1)] = None,
    ):
        async with app.state.database.transaction() as connection:
            body = await read.document(connection, library_id, document_id, revision)
        return representation(request, DocumentView.model_validate(body))

    async def mutate(request, library_id, body, key, if_match, document_id=None):
        status, result = await write(
            app.state.database,
            app.state.settings,
            library_id,
            body,
            key,
            if_match,
            document_id=document_id,
        )
        model = (
            DocumentRemoved
            if isinstance(body, LibraryCommand)
            and not isinstance(body, (AddDocument, EditDocument))
            else DocumentWritten
        )
        return representation(
            request,
            model.model_validate(result),
            status=status,
            etag=read.etag(library_id, result["revision"]),
        )

    @router.post(
        "/libraries/{library_id}/documents", response_model=DocumentWritten, status_code=201
    )
    async def add_document(
        library_id: UUID,
        body: AddDocument,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
        if_match: Annotated[str, Header()],
    ):
        return await mutate(request, library_id, body, key, if_match)

    @router.patch("/libraries/{library_id}/documents/{document_id}", response_model=DocumentWritten)
    async def edit_document(
        library_id: UUID,
        document_id: UUID,
        body: EditDocument,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
        if_match: Annotated[str, Header()],
    ):
        return await mutate(request, library_id, body, key, if_match, document_id)

    @router.delete(
        "/libraries/{library_id}/documents/{document_id}", response_model=DocumentRemoved
    )
    async def remove_document(
        library_id: UUID,
        document_id: UUID,
        body: LibraryCommand,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
        if_match: Annotated[str, Header()],
    ):
        return await mutate(request, library_id, body, key, if_match, document_id)

    app.include_router(router)
