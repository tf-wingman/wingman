"""Explicitly resume a yielded worker with the same thread, role, phase and handoff."""

from datetime import datetime
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, WireModel
from wingman_wire.protocol import Dispatch

from formation.task.handoff import ENTRY_SQL, wire
from formation.task.models import TaskStatus


class Resume(WireModel):
    actor: Actor
    reason: str = Field(min_length=1)
    interruption_entry_id: UUID

    @model_validator(mode="after")
    def explicit_actor(self):
        if self.actor.kind == "system" or not self.reason.strip():
            raise ValueError("A resumption requires a Commander or agent and a reason")
        return self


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
                "SELECT t.*,s.code AS prior_phase,p.project_manager_id "
                "FROM formation.task t JOIN formation.project p ON p.id=t.project_id "
                "LEFT JOIN formation.task_status s ON s.id=t.paused_status_id "
                "WHERE t.id=%s FOR UPDATE OF t",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        if task["status_id"] != 8 or task["pause_entry_id"] != request.interruption_entry_id:
            raise ApiError(409, "interruption_mismatch", "Identify this Task's current pause")
        if task["active_dispatch_id"]:
            raise ApiError(409, "resumption_pending", "This pause already has a pending resumption")
        if request.actor.kind == "agent":
            actor = await (
                await connection.execute(
                    "SELECT a.id FROM hangar.formation_instance a "
                    "JOIN hangar.formation_instance p ON p.id=%s "
                    "WHERE a.id=%s AND a.ended_at IS NULL AND a.cluster_id=p.cluster_id",
                    (task["project_manager_id"], request.actor.id),
                )
            ).fetchone()
            if not actor:
                raise ApiError(409, "invalid_actor", "The resuming agent belongs to this cluster")
        paused = await (
            await connection.execute(
                "SELECT e.*,d.body FROM formation.task_entry e "
                "JOIN formation.dispatch d ON d.id=e.start_dispatch_id "
                "WHERE e.id=%s AND e.task_id=%s",
                (task["pause_entry_id"], task_id),
            )
        ).fetchone()
        previous = Dispatch.model_validate(paused["body"])
        sequence = task["latest_sequence"] + 1
        event = await (
            await connection.execute(
                "INSERT INTO formation.task_entry "
                "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,role_id,"
                "from_status_id,to_status_id,payload,links) "
                "VALUES (%s,%s,18,%s,%s,%s,8,8,%s,%s) RETURNING id,at",
                (
                    task_id,
                    sequence,
                    1 if request.actor.kind == "commander" else 2,
                    request.actor.id,
                    paused["role_id"],
                    Jsonb({"comment": request.reason, "attachments": []}),
                    Jsonb({"interruption_entry_id": str(paused["id"])}),
                ),
            )
        ).fetchone()
        rows = await (
            await connection.execute(
                ENTRY_SQL + "WHERE e.task_id=%s AND e.sequence>%s ORDER BY e.sequence",
                (task_id, previous.source_sequence),
            )
        ).fetchall()
        dispatch_id = (await (await connection.execute("SELECT uuidv7() AS id")).fetchone())["id"]
        frame = previous.model_copy(
            update={
                "dispatch_id": dispatch_id,
                "operation": "resume",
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
                paused["role_id"],
                event["id"],
                Jsonb(frame.model_dump(mode="json")),
            ),
        )
        await connection.execute(
            "UPDATE formation.task SET latest_sequence=%s,active_dispatch_id=%s,"
            "updated_at=clock_timestamp() WHERE id=%s",
            (sequence, dispatch_id, task_id),
        )
        result = Resumed(
            task_id=task_id,
            entry_id=event["id"],
            status="paused",
            prior_phase=task["prior_phase"],
            requested_at=event["at"],
            stopped_at=paused["at"],
            cutoff_at=None,
            dispatch_id=dispatch_id,
        ).model_dump(mode="json")
        await receipt.finish(connection, 201, result)
        return 201, result
