"""Cluster definition directory and custom catalog administration."""

from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import Field
from wingman_wire.http import representation
from wingman_wire.models import Page, WireModel
from wingman_wire.paging import Snapshots

from hangar.agent_registry.catalog import MODELS, Catalog
from hangar.agent_registry.catalog_api import register as register_commands
from hangar.agent_registry.seed import seed_catalog


class CatalogQuery(WireModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None


@asynccontextmanager
async def lifespan(app):
    await seed_catalog(app.state.database)
    app.state.catalog = Catalog()
    yield


def register_collection(app, router, collection):
    @router.get(f"/{collection}", response_model=Page[MODELS[collection]])
    async def list_definitions(
        request: Request,
        query: Annotated[CatalogQuery, Query()],
    ):
        database = app.state.database
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = (
                None
                if query.cursor
                else await app.state.catalog.read(connection, collection, active=True)
            )
            body = await Snapshots(database).page(
                connection,
                {"catalog": collection},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, body)

    @router.get(f"/{collection}/{{record_id}}", response_model=MODELS[collection])
    async def get_definition(record_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            body = await app.state.catalog.read(connection, collection, record_id)
        return representation(request, body)


def configure(app):
    app.state.capabilities.extend(["catalog_read", "catalog_write"])
    router = APIRouter(prefix=app.state.settings.api_prefix)
    for collection in MODELS:
        register_collection(app, router, collection)
        if collection != "templates":
            register_commands(app, router, collection)
    app.include_router(router)
