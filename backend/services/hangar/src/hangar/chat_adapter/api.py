"""Inspect pending originals even when no prepared Conversation entry exists yet."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from wingman_wire.errors import ApiError
from wingman_wire.http import representation
from wingman_wire.models import Page
from wingman_wire.paging import Snapshots

from hangar.chat_adapter.inspection import inbox
from hangar.chat_adapter.models import InboundView, InboxQuery


def configure(app):
    app.state.capabilities.append("chat_delivery_read")
    router = APIRouter(prefix=app.state.settings.api_prefix + "/chat")

    @router.get("/inbox", response_model=Page[InboundView])
    async def list_inbox(request: Request, query: Annotated[InboxQuery, Query()]):
        filters = query.model_dump(mode="json", exclude={"limit", "cursor"}, exclude_none=True)
        database, cluster_id = app.state.database, app.state.settings.cluster_id
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if query.cursor else await inbox(connection, cluster_id, filters)
            body = await Snapshots(database).page(
                connection,
                {"chat_inbox": str(cluster_id), "filters": filters},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, body)

    @router.get("/inbox/{message_id}", response_model=InboundView)
    async def get_inbound(message_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            rows = await inbox(connection, app.state.settings.cluster_id, {}, message_id=message_id)
            if not rows:
                raise ApiError(404, "chat_message_not_found", "No original message in this cluster")
        return representation(request, rows[0])

    app.include_router(router)
