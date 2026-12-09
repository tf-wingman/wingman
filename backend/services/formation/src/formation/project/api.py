"""Project commands and stable paged reads use Formation's database ownership."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from pydantic import Field
from wingman_wire.http import representation
from wingman_wire.models import Page, WireModel
from wingman_wire.paging import Snapshots

from formation.project import request as requests
from formation.project.record import ProjectCreate, ProjectView, create, read


class ProjectQuery(WireModel):
    q: str | None = None
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None


class ProjectRequestQuery(WireModel):
    limit: int = Field(default=30, ge=1, le=100)
    cursor: str | None = None


def configure(app):
    router = APIRouter(prefix=app.state.settings.api_prefix)
    app.state.capabilities.append("project")

    @router.post("/projects", response_model=ProjectView, status_code=201)
    async def create_project(
        body: ProjectCreate, request: Request, key: Annotated[str, Header(alias="Idempotency-Key")]
    ):
        status, result = await create(app.state.database, body, key)
        return representation(request, result, status=status)

    @router.get("/projects/{project_id}", response_model=ProjectView)
    async def get_project(project_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            result = await read(connection, project_id)
        return representation(request, result)

    @router.post(
        "/projects/{project_id}/requests",
        response_model=requests.ProjectRequestView,
        status_code=202,
    )
    async def submit_request(
        project_id: UUID,
        body: requests.ProjectRequestInput,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await requests.create(
            app.state.database, app.state.settings, project_id, body, key
        )
        app.state.dispatcher.wake.set()
        return representation(request, result, status=status)

    @router.get(
        "/projects/{project_id}/requests/{request_id}", response_model=requests.ProjectRequestView
    )
    async def request_status(project_id: UUID, request_id: UUID, request: Request):
        async with app.state.database.transaction() as connection:
            result = await requests.read(connection, project_id, request_id)
        return representation(request, result)

    @router.get("/projects/{project_id}/requests", response_model=Page[requests.ProjectRequestView])
    async def list_requests(
        project_id: UUID, request: Request, query: Annotated[ProjectRequestQuery, Query()]
    ):
        database = app.state.database
        async with database.transaction() as connection:
            rows = None if query.cursor else await requests.read(connection, project_id)
            result = await Snapshots(database).page(
                connection,
                {"collection": "project_requests", "project_id": str(project_id)},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, result)

    @router.get("/projects", response_model=Page[ProjectView])
    async def list_projects(request: Request, query: Annotated[ProjectQuery, Query()]):
        database = app.state.database
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if query.cursor else await read(connection, q=query.q)
            result = await Snapshots(database).page(
                connection,
                {"collection": "projects", "q": query.q},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, result)

    app.include_router(router)
