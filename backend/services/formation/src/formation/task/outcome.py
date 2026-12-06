"""Worker outcomes append history and queue the next eligible role in one transaction."""

from typing import Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, AppendagePayload, WireModel
from wingman_wire.protocol import Role

from formation.task.create import check_files
from formation.task.handoff import enqueue
from formation.task.lifecycle import ROLE_ID, decide
from formation.task.models import ConversationRef, TaskStatus


class Outcome(WireModel):
    actor: Actor
    kind: Literal[
        "done",
        "failed",
        "submitted",
        "findings_submitted",
        "fix_submitted",
        "paused",
        "provider_safety_stop",
        "execution_error",
    ]
    role: Role
    start_dispatch_id: UUID
    conversation_ref: ConversationRef
    payload: AppendagePayload
    links: dict[str, UUID] = Field(default_factory=dict)

    @model_validator(mode="after")
    def worker_decision(self):
        if self.actor.kind != "agent":
            raise ValueError("The acting worker submits its outcome")
        if (
            self.kind in ("failed", "paused", "provider_safety_stop", "execution_error")
            and not self.payload.comment.strip()
        ):
            raise ValueError("An interruption, failure or execution error requires a reason")
        return self


class Appended(WireModel):
    task_id: UUID
    entry_id: UUID
    sequence: int
    status: TaskStatus


async def append_outcome(database, settings, task_id, request: Outcome, key):
    receipt = Receipt(
        database,
        request.actor,
        "append_task_entry",
        key,
        {"task_id": str(task_id), "body": request.model_dump(mode="json")},
    )
    async with database.transaction() as connection:
        replay = await receipt.lookup(connection)
    if replay:
        return replay
    await check_files(settings, request.payload.attachments)
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        task = await (
            await connection.execute(
                "SELECT * FROM formation.task WHERE id=%s FOR UPDATE",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        active = await (
            await connection.execute(
                "SELECT d.* FROM formation.dispatch d JOIN formation.task_role r "
                "ON r.task_id=d.task_id AND r.role_id=d.role_id "
                "JOIN formation.worker_binding b ON b.id=r.worker_binding_id "
                "WHERE d.id=%s AND d.task_id=%s AND b.agent_id=%s AND d.agent_id=b.agent_id",
                (request.start_dispatch_id, task_id, request.actor.id),
            )
        ).fetchone()
        if not active:
            raise ApiError(
                409, "execution_mismatch", "Outcome does not belong to the assigned worker"
            )
        is_error = request.kind == "execution_error"
        if is_error and active["role_id"] != ROLE_ID[request.role]:
            raise ApiError(
                409, "execution_mismatch", "Error does not match the recorded worker role"
            )
        transition = None if is_error else decide(task, active, request)
        pending = await (
            await connection.execute(
                "SELECT id FROM formation.dispatch WHERE target_start_dispatch_id=%s "
                "AND state_id NOT IN (4,7) LIMIT 1",
                (request.start_dispatch_id,),
            )
        ).fetchone()
        if pending and request.kind not in ("provider_safety_stop", "execution_error"):
            raise ApiError(
                409, "updates_pending", "Accepted input must be delivered before this outcome"
            )
        status_id = task["status_id"] if is_error else transition.status_id
        kind_id = {
            "submitted": 3,
            "findings_submitted": 4,
            "fix_submitted": 5,
            "done": 6,
            "failed": 7,
            "paused": 8,
            "provider_safety_stop": 9,
            "execution_error": 10,
        }[request.kind]
        sequence = task["latest_sequence"] + 1
        entry = await (
            await connection.execute(
                "INSERT INTO formation.task_entry "
                "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,role_id,from_status_id,to_status_id,"
                "start_dispatch_id,conversation_id,conversation_entry_id,payload,links) "
                "VALUES (%s,%s,%s,2,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                (
                    task_id,
                    sequence,
                    kind_id,
                    request.actor.id,
                    ROLE_ID[request.role],
                    task["status_id"],
                    status_id,
                    request.start_dispatch_id,
                    request.conversation_ref.conversation_id,
                    request.conversation_ref.entry_id,
                    Jsonb(request.payload.model_dump(mode="json")),
                    Jsonb({key: str(value) for key, value in request.links.items()}),
                ),
            )
        ).fetchone()
        for position, attachment in enumerate(request.payload.attachments):
            await connection.execute(
                "INSERT INTO formation.task_attachment (task_entry_id,hash,filename,position) "
                "VALUES (%s,%s,%s,%s)",
                (entry["id"], attachment.hash, attachment.filename, position),
            )
        if is_error:
            await connection.execute(
                "UPDATE formation.task SET latest_sequence=%s,updated_at=clock_timestamp() "
                "WHERE id=%s",
                (sequence, task_id),
            )
            status = await (
                await connection.execute(
                    "SELECT code FROM formation.task_status WHERE id=%s",
                    (status_id,),
                )
            ).fetchone()
            body = {
                "task_id": str(task_id),
                "entry_id": str(entry["id"]),
                "sequence": sequence,
                "status": status["code"],
            }
            await receipt.finish(connection, 201, body)
            return 201, body
        await connection.execute(
            "UPDATE formation.task SET status_id=%s,latest_sequence=%s,active_dispatch_id=NULL,"
            "pause_entry_id=%s,paused_status_id=%s,"
            "first_done_at=CASE WHEN %s=9 THEN clock_timestamp() ELSE first_done_at END,"
            "updated_at=clock_timestamp() WHERE id=%s",
            (
                status_id,
                sequence,
                entry["id"] if status_id == 8 else None,
                task["status_id"] if status_id == 8 else None,
                status_id,
                task_id,
            ),
        )
        if transition.freeze_scope:
            await connection.execute(
                "UPDATE formation.task SET frozen_scope_entry_id=%s,frozen_scope=effective_payload,"
                "current_submission_id=%s WHERE id=%s",
                (entry["id"], entry["id"], task_id),
            )
        elif request.kind == "findings_submitted":
            await connection.execute(
                "UPDATE formation.task SET current_findings_id=%s WHERE id=%s",
                (entry["id"], task_id),
            )
        elif request.kind == "fix_submitted":
            await connection.execute(
                "UPDATE formation.task SET current_fix_id=%s,current_submission_id=%s WHERE id=%s",
                (entry["id"], entry["id"], task_id),
            )
        if transition.next_role:
            await enqueue(connection, task_id, entry["id"], transition.next_role)
        if status_id == 11:
            await connection.execute(
                "UPDATE formation.dispatch SET state_id=7,updated_at=clock_timestamp() "
                "WHERE task_id=%s AND state_id NOT IN (4,7)",
                (task_id,),
            )
        body = {
            "task_id": str(task_id),
            "entry_id": str(entry["id"]),
            "sequence": sequence,
            "status": "blocked" if status_id == 11 else request.kind,
        }
        await receipt.finish(connection, 201, body)
        return 201, body
