"""Explicitly resume a yielded worker with the same thread, role, phase and handoff."""

from datetime import datetime
from uuid import UUID

from psycopg.types.json import Jsonb
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import WireModel
from wingman_wire.protocol import Dispatch

from formation.task.control import TaskCommand, require_actor
from formation.task.handoff import ENTRY_SQL, wire
from formation.task.models import TaskStatus


class Resume(TaskCommand):
    interruption_entry_id: UUID


class Resumed(WireModel):
    task_id: UUID
    entry_id: UUID
    status: TaskStatus
    prior_phase: TaskStatus
    requested_at: datetime
    stopped_at: datetime | None
    cutoff_at: datetime | None
    dispatch_id: UUID | None


async def resume(database, task_id, request: Resume, key):
    receipt = Receipt(
        database,
        request.actor,
        "resume_task",
        key,
        {
            "task_id": str(task_id),
            "body": request.model_dump(mode="json"),
        },
    )
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        task = await (
            await connection.execute(
                "SELECT t.*,s.code AS prior_phase,p.project_manager_id,"
                "u.entry_id AS stop_entry_id,u.state_id AS stop_state,u.prior_status_id,"
                "u.prior_dispatch_id,u.stopped_at AS stop_confirmed_at,"
                "u.cutoff_at>clock_timestamp() AS before_cutoff,us.code AS stop_prior_phase "
                "FROM formation.task t JOIN formation.project p ON p.id=t.project_id "
                "LEFT JOIN formation.task_status s ON s.id=t.paused_status_id "
                "LEFT JOIN formation.task_stop u ON u.id=t.current_stop_id "
                "LEFT JOIN formation.task_status us ON us.id=u.prior_status_id "
                "WHERE t.id=%s FOR UPDATE OF t",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        task_wide = task["status_id"] == 12
        interruption_id = task["stop_entry_id"] if task_wide else task["pause_entry_id"]
        if task["status_id"] not in (8, 12) or interruption_id != request.interruption_entry_id:
            raise ApiError(409, "interruption_mismatch", "Identify this Task's current pause")
        if task["active_dispatch_id"] and not task_wide:
            raise ApiError(409, "resumption_pending", "This pause already has a pending resumption")
        await require_actor(connection, request.actor, task["project_manager_id"])
        if task_wide and not task["before_cutoff"]:
            raise ApiError(409, "stop_expired", "The current stop reached its cancellation cutoff")
        if task_wide and task["stop_state"] != 2:
            raise ApiError(
                409, "stop_unconfirmed", "Confirm the previous execution stopped before resuming"
            )
        source = await (
            await connection.execute(
                "SELECT e.*,d.body FROM formation.task_entry e "
                "JOIN formation.dispatch d ON d.id=e.start_dispatch_id "
                "WHERE e.id=%s AND e.task_id=%s",
                (task["pause_entry_id"], task_id),
            )
        ).fetchone()
        next_status = task["prior_status_id"] if task_wide else 8
        prior_phase = task["stop_prior_phase"] if task_wide else task["prior_phase"]
        previous = None
        if task_wide and next_status != 8:
            original = await (
                await connection.execute(
                    "SELECT body FROM formation.dispatch WHERE id=%s",
                    (task["prior_dispatch_id"],),
                )
            ).fetchone()
            previous = Dispatch.model_validate(original["body"])
        elif not task_wide:
            previous = Dispatch.model_validate(source["body"])
        role_id = {"assignee": 1, "tester": 2, "fixer": 3}[previous.role] if previous else None
        sequence = task["latest_sequence"] + 1
        event = await (
            await connection.execute(
                "INSERT INTO formation.task_entry "
                "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,role_id,"
                "from_status_id,to_status_id,payload,links) "
                "VALUES (%s,%s,18,%s,%s,%s,%s,%s,%s,%s) RETURNING id,at",
                (
                    task_id,
                    sequence,
                    1 if request.actor.kind == "commander" else 2,
                    request.actor.id,
                    role_id,
                    task["status_id"],
                    next_status,
                    Jsonb({"comment": request.reason, "attachments": []}),
                    Jsonb({"interruption_entry_id": str(interruption_id)}),
                ),
            )
        ).fetchone()
        dispatch_id = None
        if previous:
            rows = await (
                await connection.execute(
                    ENTRY_SQL + "WHERE e.task_id=%s AND e.sequence>%s ORDER BY e.sequence",
                    (task_id, previous.source_sequence),
                )
            ).fetchall()
            dispatch_id = (await (await connection.execute("SELECT uuidv7() AS id")).fetchone())[
                "id"
            ]
            frame = previous.model_copy(
                update={
                    "dispatch_id": dispatch_id,
                    "operation": "start" if task_wide and next_status in (1, 3, 5, 7) else "resume",
                    "source_entry_id": event["id"],
                    "source_sequence": sequence,
                    "history": [*previous.history, *[wire(row) for row in rows]],
                }
            )
            node = await (
                await connection.execute(
                    "SELECT node_id FROM formation.worker_binding WHERE task_id=%s AND agent_id=%s",
                    (task_id, previous.agent_id),
                )
            ).fetchone()
            await connection.execute(
                "INSERT INTO formation.dispatch "
                "(id,task_id,agent_id,node_id,role_id,source_entry_id,body) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    dispatch_id,
                    task_id,
                    previous.agent_id,
                    node["node_id"],
                    role_id,
                    event["id"],
                    Jsonb(frame.model_dump(mode="json")),
                ),
            )
        await connection.execute(
            "UPDATE formation.task SET latest_sequence=%s,active_dispatch_id=%s,status_id=%s,"
            "current_stop_id=NULL,"
            "updated_at=clock_timestamp() WHERE id=%s",
            (sequence, dispatch_id, next_status, task_id),
        )
        result = Resumed(
            task_id=task_id,
            entry_id=event["id"],
            status=prior_phase if task_wide else "paused",
            prior_phase=prior_phase,
            requested_at=event["at"],
            stopped_at=task["stop_confirmed_at"] if task_wide else source["at"],
            cutoff_at=None,
            dispatch_id=dispatch_id,
        ).model_dump(mode="json")
        await receipt.finish(connection, 201, result)
        return 201, result
