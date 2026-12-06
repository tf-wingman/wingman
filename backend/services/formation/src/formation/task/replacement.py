"""Reserve fresh successor workers and release their first turn only after the old stop."""

import json
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import TaskPayload, WireModel
from wingman_wire.protocol import Dispatch

from formation.project.record import MEMBERSHIP_LOCK
from formation.task.cancellation import cancel_locked
from formation.task.control import TaskCommand, require_actor
from formation.task.create import TaskCreate, check_files, create_locked
from formation.task.handoff import continue_turn
from formation.task.views import history


class Successor(WireModel):
    assignee_id: UUID
    tester_id: UUID | None
    fixer_id: UUID | None
    payload: TaskPayload
    related_task_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def fixed_roles(self):
        if (self.tester_id is None) != (self.fixer_id is None):
            raise ValueError("Tester and Fixer must both be set or both be null")
        if len(self.related_task_ids) != len(set(self.related_task_ids)):
            raise ValueError("Related Task IDs cannot repeat")
        return self


class Replacement(TaskCommand):
    successor: Successor


class Replaced(WireModel):
    operation_id: UUID
    old_task_id: UUID
    old_status: Literal["cancelled"]
    successor_id: UUID
    state: Literal["waiting_for_stop", "ready"]


async def takeover_payload(connection, task, proposed):
    """Retain the PM's summary and the exact recorded progress, findings, fixes and files."""
    entries = await history(connection, task["id"])
    attachments = {}
    for reference in proposed.attachments:
        attachments[(reference.hash, reference.filename)] = reference.model_dump(mode="json")
    for source in [task["effective_payload"], *[entry["payload"] for entry in entries]]:
        for reference in source["attachments"]:
            attachments[(reference["hash"], reference["filename"])] = reference
    record = {
        "task_id": str(task["id"]),
        "effective_payload": task["effective_payload"],
        "history": entries,
    }
    return TaskPayload(
        title=proposed.title,
        description=proposed.description
        + "\n\nRecorded work from the replaced Task:\n"
        + json.dumps(record, default=str, ensure_ascii=False, separators=(",", ":")),
        attachments=list(attachments.values()),
    )


async def activate(connection, old_task_id):
    """Release confirmed gates in order, including a successor replaced before it began."""
    parent = await (
        await connection.execute(
            "SELECT id FROM formation.task_replacement "
            "WHERE successor_task_id=%s AND activated_at IS NULL",
            (old_task_id,),
        )
    ).fetchone()
    if parent:
        return False
    while True:
        row = await (
            await connection.execute(
                "SELECT r.*,t.status_id,t.latest_sequence,"
                "s.state_id AS stop_state,d.body FROM formation.task_replacement r "
                "JOIN formation.task t ON t.id=r.successor_task_id "
                "JOIN formation.task_stop s ON s.id=r.stop_id "
                "JOIN formation.dispatch d ON d.id=r.successor_dispatch_id "
                "WHERE r.old_task_id=%s FOR UPDATE OF r,t",
                (old_task_id,),
            )
        ).fetchone()
        if not row or row["activated_at"]:
            return bool(row and row["activated_at"])
        if row["stop_state"] != 2 or row["status_id"] not in (1, 13):
            return False
        if row["status_id"] == 1:
            dispatch_id = row["successor_dispatch_id"]
            if row["latest_sequence"] > 1:
                latest = await (
                    await connection.execute(
                        "SELECT id FROM formation.task_entry WHERE task_id=%s AND sequence=%s",
                        (row["successor_task_id"], row["latest_sequence"]),
                    )
                ).fetchone()
                dispatch_id = await continue_turn(
                    connection,
                    Dispatch.model_validate(row["body"]),
                    latest["id"],
                    row["latest_sequence"],
                    operation="start",
                )
                await connection.execute(
                    "UPDATE formation.dispatch SET state_id=7,"
                    "updated_at=clock_timestamp() WHERE id=%s",
                    (row["successor_dispatch_id"],),
                )
            await connection.execute(
                "UPDATE formation.task SET active_dispatch_id=%s,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (dispatch_id, row["successor_task_id"]),
            )
        await connection.execute(
            "UPDATE formation.task_replacement SET activated_at=clock_timestamp(),"
            "updated_at=clock_timestamp() WHERE id=%s",
            (row["id"],),
        )
        if row["status_id"] == 1:
            return True
        old_task_id = row["successor_task_id"]


async def release_ready(database):
    """Recheck gates after a held successor's own stop is released or cancelled."""
    async with database.transaction() as connection:
        rows = await (
            await connection.execute(
                "SELECT r.old_task_id FROM formation.task_replacement r "
                "JOIN formation.task old ON old.id=r.old_task_id "
                "JOIN formation.task t ON t.id=r.successor_task_id "
                "JOIN formation.task_stop s ON s.id=r.stop_id "
                "WHERE r.activated_at IS NULL AND s.state_id=2 "
                "AND t.status_id IN (1,13) AND NOT EXISTS ("
                "SELECT 1 FROM formation.task_replacement prior "
                "WHERE prior.successor_task_id=r.old_task_id AND prior.activated_at IS NULL) "
                "ORDER BY r.created_at,r.id LIMIT 100 FOR UPDATE OF old SKIP LOCKED"
            )
        ).fetchall()
        for row in rows:
            await activate(connection, row["old_task_id"])


async def replace(database, settings, task_id, request: Replacement, key):
    receipt = Receipt(
        database,
        request.actor,
        "replace_task",
        key,
        {"task_id": str(task_id), "body": request.model_dump(mode="json")},
    )
    async with database.transaction() as connection:
        replay = await receipt.lookup(connection)
    if replay:
        return replay
    await check_files(settings, request.successor.payload.attachments)
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        task = await (
            await connection.execute(
                "SELECT t.*,p.project_manager_id FROM formation.task t "
                "JOIN formation.project p ON p.id=t.project_id "
                "WHERE t.id=%s FOR UPDATE OF t",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        if request.actor.kind != "agent" or request.actor.id != task["project_manager_id"]:
            raise ApiError(
                409, "replacement_requires_pm", "Only this Project's PM may replace work"
            )
        await require_actor(connection, request.actor, task["project_manager_id"])
        if task["status_id"] in (9, 10, 11, 13):
            raise ApiError(409, "task_terminal", "Only unfinished work can be replaced")
        payload = await takeover_payload(connection, task, request.successor.payload)
        successor = TaskCreate(
            actor=request.actor,
            creator_id=request.actor.id,
            project_id=task["project_id"],
            assignee_id=request.successor.assignee_id,
            tester_id=request.successor.tester_id,
            fixer_id=request.successor.fixer_id,
            payload=payload,
            related_task_ids=list(dict.fromkeys([task_id, *request.successor.related_task_ids])),
        )
        created = await create_locked(connection, successor)
        successor_id = UUID(created["task_id"])
        await connection.execute(
            "UPDATE formation.task SET active_dispatch_id=NULL WHERE id=%s", (successor_id,)
        )
        await cancel_locked(
            connection, task, request.actor, f"Assignee replacement: {request.reason}"
        )
        reservation = await (
            await connection.execute(
                "INSERT INTO formation.task_replacement "
                "(old_task_id,successor_task_id,successor_dispatch_id,stop_id,"
                "authorized_by_id,reason) "
                "SELECT %s,%s,%s,current_stop_id,%s,%s "
                "FROM formation.task WHERE id=%s RETURNING id",
                (
                    task_id,
                    successor_id,
                    UUID(created["dispatch_id"]),
                    request.actor.id,
                    request.reason,
                    task_id,
                ),
            )
        ).fetchone()
        ready = await activate(connection, task_id)
        body = {
            "operation_id": str(reservation["id"]),
            "old_task_id": str(task_id),
            "old_status": "cancelled",
            "successor_id": str(successor_id),
            "state": "ready" if ready else "waiting_for_stop",
        }
        await receipt.finish(connection, 201, body)
        return 201, body
