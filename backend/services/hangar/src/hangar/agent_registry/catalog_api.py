"""Custom catalog administration uses the same deployment and revision contracts as reads."""

from typing import Annotated
from uuid import UUID

from fastapi import Header, Request
from wingman_wire.http import representation

from hangar.agent_registry import catalog_models as models
from hangar.agent_registry.catalog import MODELS
from hangar.agent_registry.catalog_commands import write


def register(app, router, collection):
    Create, Clone, Edit = (
        (models.GroupCreate, models.GroupClone, models.GroupEdit)
        if collection == "groups"
        else (models.HarnessCreate, models.HarnessClone, models.HarnessEdit)
    )

    async def command(request, body, key, record_id=None, operation="add", if_match=None):
        status, result = await write(
            app.state.database,
            collection,
            body,
            key,
            record_id=record_id,
            operation=operation,
            if_match=if_match,
        )
        return representation(request, result, status=status)

    @router.post(f"/{collection}", response_model=MODELS[collection], status_code=201)
    async def add(
        request: Request,
        body: Create,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
    ):
        return await command(request, body, key)

    @router.post(
        f"/{collection}/{{record_id}}/clones", response_model=MODELS[collection], status_code=201
    )
    async def clone(
        record_id: UUID,
        request: Request,
        body: Clone,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
    ):
        return await command(request, body, key, record_id, "clone")

    @router.patch(f"/{collection}/{{record_id}}", response_model=MODELS[collection])
    async def edit(
        record_id: UUID,
        request: Request,
        body: Edit,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
        if_match: Annotated[str, Header()],
    ):
        return await command(request, body, key, record_id, "edit", if_match)

    @router.delete(f"/{collection}/{{record_id}}", response_model=models.Removed)
    async def remove(
        record_id: UUID,
        request: Request,
        body: models.Command,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
        if_match: Annotated[str, Header()],
    ):
        return await command(request, body, key, record_id, "remove", if_match)
