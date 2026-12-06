"""Membership directory reads from any Hangar member."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from wingman_wire.http import representation
from wingman_wire.paging import Snapshots

from hangar.agent_registry.api import CatalogQuery
from hangar.agent_registry.node_commands import AddNode
from hangar.agent_registry.node_removal import PendingRemoval, RemovedNode
from hangar.agent_registry.nodes import NodePage, NodeView
from hangar.agent_registry.preflight import InstalledNode, ProbeRequest, ProbeResult
from hangar.agent_registry.removal_reservation import RemoveNode


def configure(app):
    app.state.capabilities.append("node_directory")
    router = APIRouter(prefix=app.state.settings.api_prefix)

    @router.get("/node-identity", response_model=InstalledNode)
    async def installed_node(request: Request):
        return representation(request, InstalledNode.local(app.state.settings))

    @router.post("/node-probes", response_model=ProbeResult)
    async def probe_node(
        request: Request,
        body: ProbeRequest,
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
    ):
        status, result = await app.state.node_commands.probe(body, idempotency_key)
        return representation(request, result, status=status)

    @router.post("/nodes", response_model=NodeView, status_code=201)
    async def add_node(
        request: Request,
        body: AddNode,
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
        if_match: Annotated[str, Header()],
    ):
        status, result = await app.state.node_commands.add(body, idempotency_key, if_match)
        return representation(request, result, status=status)

    @router.get("/nodes", response_model=NodePage)
    async def list_nodes(request: Request, query: Annotated[CatalogQuery, Query()]):
        database = app.state.database
        directory = app.state.nodes
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            query_key = {"collection": "nodes", "cluster_id": str(directory.settings.cluster_id)}
            rows = None if query.cursor else await directory.read(connection)
            body = await Snapshots(database).page(
                connection,
                query_key,
                rows,
                cursor=query.cursor,
                limit=query.limit,
                context={"membership_revision": await directory.membership_revision(connection)},
            )
            # The revision belongs to the snapshot, even if membership changed between pages.
            snapshot = await Snapshots(database).load(connection, body["snapshot"])
            body["membership_revision"] = snapshot["context"]["membership_revision"]
            body["membership_etag"] = f'"membership-{body["membership_revision"]}"'
        return representation(request, body)

    @router.get("/nodes/{node_id}", response_model=NodeView)
    async def get_node(node_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            body = await app.state.nodes.read(connection, node_id)
        return representation(request, body)

    @router.delete(
        "/nodes/{node_id}", response_model=RemovedNode, responses={202: {"model": PendingRemoval}}
    )
    async def remove_node(
        node_id: UUID,
        body: RemoveNode,
        request: Request,
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
        if_match: Annotated[str, Header()],
    ):
        status, result = await app.state.node_removal.remove(
            node_id, body, idempotency_key, if_match
        )
        if status >= 400:
            return JSONResponse(result, status_code=status)
        response = (PendingRemoval if status == 202 else RemovedNode).model_validate(result)
        return representation(request, response, status=status)

    app.include_router(router)
