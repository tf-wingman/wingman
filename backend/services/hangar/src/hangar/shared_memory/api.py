"""Memory recall is cluster-wide; every append retains its original DM provenance."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from wingman_wire.http import representation
from wingman_wire.models import Page
from wingman_wire.paging import Snapshots

from hangar.shared_memory.models import MemoryView, ProposeMemory, Recall
from hangar.shared_memory.store import get, propose, recall


def configure(app):
    app.state.capabilities.append("shared_memory")
    router = APIRouter(prefix=app.state.settings.api_prefix)

    @router.get("/memory", response_model=Page[MemoryView])
    async def list_memory(request: Request, query: Annotated[Recall, Query()]):
        filters = query.model_dump(mode="json", exclude={"limit", "cursor"}, exclude_none=True)
        database, cluster_id = app.state.database, app.state.settings.cluster_id
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if query.cursor else await recall(connection, cluster_id, filters)
            body = await Snapshots(database).page(
                connection,
                {"memory": str(cluster_id), "filters": filters},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, body)

    @router.get("/memory/{memory_id}", response_model=MemoryView)
    async def get_memory(memory_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            body = await get(connection, app.state.settings.cluster_id, memory_id)
        return representation(request, body)

    @router.post("/memory", response_model=MemoryView, status_code=201)
    async def propose_memory(
        request: Request,
        body: ProposeMemory,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
    ):
        status, result = await propose(app.state.database, app.state.settings, body, key)
        return representation(request, result, status=status)

    app.include_router(router)
