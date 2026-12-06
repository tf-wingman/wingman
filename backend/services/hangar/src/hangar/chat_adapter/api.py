"""Inspect pending originals even when no prepared Conversation entry exists yet."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from wingman_wire.errors import ApiError
from wingman_wire.http import representation
from wingman_wire.models import Page
from wingman_wire.paging import Snapshots

from hangar.chat_adapter.inspection import accounts, inbox, outbox
from hangar.chat_adapter.models import (
    AccountView,
    ChatQuery,
    InboundView,
    InboxQuery,
    OutboundView,
    OutboxQuery,
    PublishMessage,
)
from hangar.chat_adapter.publication import publish


def configure(app):
    app.state.capabilities.extend(["chat_delivery_read", "chat_output"])
    router = APIRouter(prefix=app.state.settings.api_prefix + "/chat")

    async def page(request, query, collection, read):
        filters = query.model_dump(mode="json", exclude={"limit", "cursor"}, exclude_none=True)
        database, cluster_id = app.state.database, app.state.settings.cluster_id
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if query.cursor else await read(connection, cluster_id, filters)
            body = await Snapshots(database).page(
                connection,
                {"collection": collection, "cluster_id": str(cluster_id), "filters": filters},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, body)

    @router.get("/inbox", response_model=Page[InboundView])
    async def list_inbox(request: Request, query: Annotated[InboxQuery, Query()]):
        return await page(request, query, "chat_inbox", inbox)

    @router.get("/outbox", response_model=Page[OutboundView])
    async def list_outbox(request: Request, query: Annotated[OutboxQuery, Query()]):
        return await page(request, query, "chat_outbox", outbox)

    @router.post("/outbox", response_model=OutboundView, status_code=201)
    async def publish_output(
        request: Request,
        body: PublishMessage,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
    ):
        status, result = await publish(app.state.database, app.state.settings, body, key)
        return representation(request, result, status=status)

    @router.get("/accounts", response_model=Page[AccountView])
    async def list_accounts(request: Request, query: Annotated[ChatQuery, Query()]):
        return await page(request, query, "chat_accounts", accounts)

    @router.get("/outbox/{message_id}", response_model=OutboundView)
    async def get_outbound(message_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            rows = await outbox(
                connection, app.state.settings.cluster_id, {}, message_id=message_id
            )
            if not rows:
                raise ApiError(404, "chat_message_not_found", "No outgoing message in this cluster")
        return representation(request, rows[0])

    @router.get("/inbox/{message_id}", response_model=InboundView)
    async def get_inbound(message_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            rows = await inbox(connection, app.state.settings.cluster_id, {}, message_id=message_id)
            if not rows:
                raise ApiError(404, "chat_message_not_found", "No original message in this cluster")
        return representation(request, rows[0])

    app.include_router(router)
