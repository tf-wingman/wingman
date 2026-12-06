"""Transcript inspection is read-only and spans every stored instance in the cluster."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from wingman_wire.http import representation

from hangar.conversation.views import EntryWindow, WindowQuery
from hangar.conversation.window import window


def configure(app):
    app.state.capabilities.append("transcript_read")
    router = APIRouter(prefix=app.state.settings.api_prefix)

    @router.get("/conversations/{conversation_id}/entries", response_model=EntryWindow)
    async def entries(
        conversation_id: UUID, request: Request, query: Annotated[WindowQuery, Query()]
    ):
        database = app.state.database
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            body = await window(
                database, connection, app.state.settings.cluster_id, conversation_id, query
            )
        return representation(request, body)

    app.include_router(router)
