"""Creation commits the first eligible dispatch; execution starts only on connector evidence."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from pydantic import Field
from wingman_wire.http import representation
from wingman_wire.models import Page, WireModel
from wingman_wire.paging import Snapshots
from wingman_wire.protocol import HistoryEntry

from formation.task.annotation import Annotation, append_annotation
from formation.task.board import board
from formation.task.cancellation import Cancellation, cancel
from formation.task.control import TaskCommand
from formation.task.create import TaskCreate, create
from formation.task.follower import Follow, Following, set_following
from formation.task.handoff import ENTRY_SQL, wire
from formation.task.models import TaskCreated, TaskDetail, TaskHistoryEntry
from formation.task.outcome import Appended, Outcome, append_outcome
from formation.task.read_models import BoardQuery, BoardView, TaskCard, TaskFilters, TasksQuery
from formation.task.read_snapshot import capture, decode_cursor, page
from formation.task.replacement import Replaced, Replacement, replace
from formation.task.reports import ReportQuery, ReportView, build_report
from formation.task.resumption import Resume, Resumed, resume
from formation.task.stopping import stop
from formation.task.thread_loss import ReportedLoss, ThreadLoss, report
from formation.task.views import detail, history, latest_sequence


class DetailQuery(WireModel):
    sequence: int | None = Field(default=None, ge=1)


class PageQuery(WireModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None


class HistoryQuery(DetailQuery, PageQuery):
    pass


def configure(app):
    router = APIRouter(prefix=app.state.settings.api_prefix)
    app.state.capabilities.extend(["task_create", "task_read", "task_board", "task_reports"])

    @router.get("/reports", response_model=ReportView)
    async def get_reports(request: Request, query: Annotated[ReportQuery, Query()]):
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            record = await capture(app.state.database, connection, query.snapshot)
        return representation(request, ReportView.model_validate(build_report(record, query)))

    @router.get("/board", response_model=BoardView)
    async def get_board(request: Request, query: Annotated[BoardQuery, Query()]):
        filters = query.model_dump(
            mode="json", include=set(TaskFilters.model_fields), exclude_none=True
        )
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            record = await capture(app.state.database, connection, query.snapshot)
        return representation(
            request,
            BoardView.model_validate(board(record, filters, query.limit, query.selected_task_id)),
        )

    @router.get("/tasks", response_model=Page[TaskCard])
    async def list_tasks(request: Request, query: Annotated[TasksQuery, Query()]):
        filters = query.model_dump(
            mode="json", include=set(TaskFilters.model_fields) | {"lane"}, exclude_none=True
        )
        snapshot_id, offset = query.snapshot, 0
        if query.cursor:
            snapshot_id, offset = decode_cursor(query.cursor, filters, snapshot_id)
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            record = await capture(app.state.database, connection, snapshot_id)
        return representation(
            request,
            Page[TaskCard].model_validate(page(record, filters, limit=query.limit, offset=offset)),
        )

    @router.post("/tasks", status_code=201, response_model=TaskCreated)
    async def create_task(
        body: TaskCreate, request: Request, key: Annotated[str, Header(alias="Idempotency-Key")]
    ):
        status, result = await create(app.state.database, app.state.settings, body, key)
        app.state.dispatcher.wake.set()
        return representation(request, TaskCreated.model_validate(result), status=status)

    @router.post("/tasks/{task_id}/entries", response_model=Appended, status_code=201)
    async def post_entry(
        task_id: UUID,
        body: Annotated[Outcome | Annotation, Field(discriminator="kind")],
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        append = append_outcome if isinstance(body, Outcome) else append_annotation
        status, result = await append(app.state.database, app.state.settings, task_id, body, key)
        app.state.dispatcher.wake.set()
        return representation(request, Appended.model_validate(result), status=status)

    @router.get("/tasks/{task_id}", response_model=TaskDetail)
    async def get_task(task_id: UUID, request: Request, query: Annotated[DetailQuery, Query()]):
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            result = await detail(connection, task_id, query.sequence)
        return representation(request, TaskDetail.model_validate(result))

    @router.put("/tasks/{task_id}/followers/{agent_id}", response_model=Following)
    async def follow_task(
        task_id: UUID,
        agent_id: UUID,
        body: Follow,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await set_following(
            app.state.database, task_id, agent_id, body, key, following=True
        )
        return representation(request, Following.model_validate(result), status=status)

    @router.delete("/tasks/{task_id}/followers/{agent_id}", response_model=Following)
    async def unfollow_task(
        task_id: UUID,
        agent_id: UUID,
        body: Follow,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await set_following(
            app.state.database, task_id, agent_id, body, key, following=False
        )
        return representation(request, Following.model_validate(result), status=status)

    @router.post("/tasks/{task_id}/resumptions", response_model=Resumed, status_code=201)
    async def resume_task(
        task_id: UUID,
        body: Resume,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await resume(app.state.database, task_id, body, key)
        app.state.dispatcher.wake.set()
        return representation(request, Resumed.model_validate(result), status=status)

    @router.post("/tasks/{task_id}/stops", response_model=Resumed, status_code=201)
    async def stop_task(
        task_id: UUID,
        body: TaskCommand,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await stop(app.state.database, task_id, body, key)
        app.state.dispatcher.wake.set()
        return representation(request, Resumed.model_validate(result), status=status)

    @router.post("/tasks/{task_id}/cancellations", response_model=Resumed, status_code=201)
    async def cancel_task(
        task_id: UUID,
        body: Cancellation,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await cancel(app.state.database, task_id, body, key)
        app.state.dispatcher.wake.set()
        return representation(request, Resumed.model_validate(result), status=status)

    @router.post("/tasks/{task_id}/replacements", response_model=Replaced, status_code=201)
    async def replace_task(
        task_id: UUID,
        body: Replacement,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await replace(app.state.database, app.state.settings, task_id, body, key)
        app.state.dispatcher.wake.set()
        return representation(request, Replaced.model_validate(result), status=status)

    @router.post("/runtime/thread-losses", response_model=ReportedLoss, status_code=201)
    async def thread_loss(
        body: ThreadLoss,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ):
        status, result = await report(app.state.database, body, key)
        app.state.dispatcher.wake.set()
        return representation(request, ReportedLoss.model_validate(result), status=status)

    @router.get("/tasks/{task_id}/history", response_model=Page[TaskHistoryEntry])
    async def get_history(task_id: UUID, request: Request, query: Annotated[HistoryQuery, Query()]):
        database = app.state.database
        async with database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = None if query.cursor else await history(connection, task_id, query.sequence)
            result = await Snapshots(database).page(
                connection,
                {"task_history": str(task_id), "sequence": query.sequence},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, Page[TaskHistoryEntry].model_validate(result))

    @router.get("/tasks/{task_id}/questions", response_model=Page[HistoryEntry])
    async def get_questions(task_id: UUID, request: Request, query: Annotated[PageQuery, Query()]):
        database = app.state.database
        async with database.transaction() as connection:
            rows = None
            if not query.cursor:
                await latest_sequence(connection, task_id)
                questions = await (
                    await connection.execute(
                        ENTRY_SQL + "WHERE e.task_id=%s AND k.code='question' AND NOT EXISTS "
                        "(SELECT 1 FROM formation.task_entry answer "
                        "JOIN formation.task_entry_kind ak ON ak.id=answer.kind_id "
                        "WHERE answer.task_id=e.task_id AND ak.code='answer' "
                        "AND answer.links->>'question_entry_id'=e.id::text) "
                        "ORDER BY e.sequence",
                        (task_id,),
                    )
                ).fetchall()
                rows = [wire(row).model_dump(mode="json") for row in questions]
            result = await Snapshots(database).page(
                connection,
                {"task_questions": str(task_id)},
                rows,
                cursor=query.cursor,
                limit=query.limit,
            )
        return representation(request, result)

    app.include_router(router)
