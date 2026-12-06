"""Cluster-wide instance inspection retains idle, unreachable and ended agents."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from wingman_wire.http import representation
from wingman_wire.models import Page
from wingman_wire.paging import Snapshots

from hangar.agent_registry.instances import InstanceDirectory, InstanceQuery, InstanceView
from hangar.agent_registry.settings_change import InstanceSettingsPatch
from hangar.agent_registry.settings_change import apply as apply_settings
from hangar.agent_registry.spawning import SpawnRequest


def configure(app):
    app.state.capabilities.extend(["instance_directory", "instance_create", "instance_settings"])
    router = APIRouter(prefix=app.state.settings.api_prefix)
    directory = InstanceDirectory(app.state.settings)

    @router.post(
        "/instances",
        response_model=InstanceView,
        status_code=201,
        responses={
            202: {
                "model": InstanceView,
                "description": "Reserved instance awaiting provider confirmation",
            }
        },
    )
    async def create_instance(
        request: Request,
        body: SpawnRequest,
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
    ):
        status, result = await app.state.instance_commands.create(body, idempotency_key)
        return representation(request, result, status=status)

    @router.patch("/instances/{instance_id}/settings", response_model=InstanceView)
    async def patch_settings(
        instance_id: UUID,
        request: Request,
        body: InstanceSettingsPatch,
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
        if_match: Annotated[str, Header()],
    ):
        status, result = await apply_settings(
            app.state.instance_commands, instance_id, body, idempotency_key, if_match
        )
        return representation(request, result, status=status)

    @router.get("/instances", response_model=Page[InstanceView])
    async def list_instances(request: Request, query: Annotated[InstanceQuery, Query()]):
        filters = query.model_dump(exclude={"cursor", "limit"}, mode="json", exclude_none=True)
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if query.cursor else await directory.read(connection, filters=filters)
            body = await Snapshots(app.state.database).page(
                connection,
                {
                    "collection": "instances",
                    "filters": filters,
                    "cluster_id": str(app.state.settings.cluster_id),
                },
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, body)

    @router.get("/instances/{instance_id}", response_model=InstanceView)
    async def get_instance(instance_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            body = await directory.read(connection, instance_id)
        return representation(request, body)

    app.include_router(router)
