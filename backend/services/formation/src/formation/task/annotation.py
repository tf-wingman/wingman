"""Append participant input and queue it for the current worker without altering the turn."""

from typing import Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, AppendagePayload, TaskAmendment, TaskPayload, WireModel
from wingman_wire.protocol import Dispatch, Role

from formation.task.control import require_actor
from formation.task.create import check_files
from formation.task.handoff import entry as history_entry
from formation.task.models import ConversationRef

KINDS = {
    "comment": 11,
    "question": 12,
    "answer": 13,
    "progress": 14,
    "correction": 15,
    "scope_amendment": 16,
}


class Annotation(WireModel):
    actor: Actor
    kind: Literal["comment", "question", "answer", "progress", "correction", "scope_amendment"]
    payload: AppendagePayload
    role: Role | None = None
    start_dispatch_id: UUID | None = None
    conversation_ref: ConversationRef | None = None
    links: dict[str, UUID] = Field(default_factory=dict)
    amendment: TaskAmendment | None = None

    @model_validator(mode="after")
    def meaningful_metadata(self):
        if self.actor.kind == "system":
            raise ValueError("Participants append as Commander or agent")
        if (self.kind == "scope_amendment") != (self.amendment is not None):
            raise ValueError("Only a scope amendment supplies revised effective fields")
        if self.kind == "correction" and "supersedes_entry_id" not in self.links:
            raise ValueError("A correction identifies the entry it supersedes")
        if self.start_dispatch_id and not self.role:
            raise ValueError("A worker execution reference also specifies its role")
        if self.role and self.actor.kind != "agent":
            raise ValueError("Only an assigned agent can act in a worker role")
        return self


async def append_annotation(database, settings, task_id, request: Annotation, key):
    receipt = Receipt(
        database,
        request.actor,
        "append_task_entry",
        key,
        {
            "task_id": str(task_id),
            "body": request.model_dump(mode="json"),
        },
    )
    async with database.transaction() as connection:
        replay = await receipt.lookup(connection)
    if replay:
        return replay
    await check_files(
        settings,
        request.payload.attachments
        + (request.amendment.attachments or [] if request.amendment else []),
    )
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        task = await (
            await connection.execute(
                "SELECT t.*,p.project_manager_id,s.code AS status,d.body AS active_body,"
                "d.node_id AS active_node_id,d.role_id AS active_role_id "
                "FROM formation.task t JOIN formation.project p ON p.id=t.project_id "
                "JOIN formation.task_status s ON s.id=t.status_id "
                "LEFT JOIN formation.dispatch d ON d.id=t.active_dispatch_id "
                "WHERE t.id=%s FOR UPDATE OF t",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        await require_actor(connection, request.actor, task["project_manager_id"])
        if request.amendment and (
            task["status_id"] != 2
            or request.actor.kind != "agent"
            or request.actor.id != task["project_manager_id"]
        ):
            raise ApiError(
                409, "scope_frozen", "Only the Project Manager may amend scope during In Progress"
            )
        if request.role:
            role = await (
                await connection.execute(
                    "SELECT agent_id FROM formation.worker_assignment WHERE task_id=%s AND role=%s",
                    (task_id, request.role),
                )
            ).fetchone()
            if not role or role["agent_id"] != request.actor.id:
                raise ApiError(409, "role_mismatch", "This agent does not hold that immutable role")
            if request.start_dispatch_id:
                source = await (
                    await connection.execute(
                        "SELECT agent_id,role_id FROM formation.dispatch "
                        "WHERE id=%s AND task_id=%s",
                        (request.start_dispatch_id, task_id),
                    )
                ).fetchone()
                if (
                    not source
                    or source["agent_id"] != request.actor.id
                    or source["role_id"] != {"assignee": 1, "tester": 2, "fixer": 3}[request.role]
                ):
                    raise ApiError(
                        409, "execution_mismatch", "The referenced turn belongs to another worker"
                    )
        for name in ("supersedes_entry_id", "question_entry_id"):
            if name in request.links:
                source = await history_entry(connection, task_id, request.links[name])
                if name == "question_entry_id" and source.kind != "question":
                    raise ApiError(422, "not_a_question", "The answer references a question entry")
        sequence = task["latest_sequence"] + 1
        event = await (
            await connection.execute(
                "INSERT INTO formation.task_entry "
                "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,role_id,"
                "from_status_id,to_status_id,start_dispatch_id,conversation_id,"
                "conversation_entry_id,payload,links,amendment) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                (
                    task_id,
                    sequence,
                    KINDS[request.kind],
                    1 if request.actor.kind == "commander" else 2,
                    request.actor.id,
                    {"assignee": 1, "tester": 2, "fixer": 3}.get(request.role),
                    task["status_id"],
                    task["status_id"],
                    request.start_dispatch_id,
                    request.conversation_ref.conversation_id if request.conversation_ref else None,
                    request.conversation_ref.entry_id if request.conversation_ref else None,
                    Jsonb(request.payload.model_dump(mode="json")),
                    Jsonb({name: str(value) for name, value in request.links.items()}),
                    Jsonb(request.amendment.model_dump(mode="json")) if request.amendment else None,
                ),
            )
        ).fetchone()
        for position, attachment in enumerate(request.payload.attachments):
            await connection.execute(
                "INSERT INTO formation.task_attachment (task_entry_id,hash,filename,position) "
                "VALUES (%s,%s,%s,%s)",
                (event["id"], attachment.hash, attachment.filename, position),
            )
        effective = task["effective_payload"]
        if request.amendment:
            effective = TaskPayload.model_validate(
                effective | request.amendment.model_dump(mode="json")
            ).model_dump(mode="json")
            for position, attachment in enumerate(request.amendment.attachments or []):
                await connection.execute(
                    "INSERT INTO formation.file_in_scope_amendment "
                    "(task_entry_id,hash,filename,position) VALUES (%s,%s,%s,%s)",
                    (event["id"], attachment.hash, attachment.filename, position),
                )
        await connection.execute(
            "UPDATE formation.task SET latest_sequence=%s,effective_payload=%s,"
            "updated_at=clock_timestamp() WHERE id=%s",
            (sequence, Jsonb(effective), task_id),
        )
        if task["active_body"] and task["status_id"] not in (9, 10, 11, 12, 13):
            current = Dispatch.model_validate(task["active_body"])
            if request.actor.id != current.agent_id:
                dispatch_id = (
                    await (await connection.execute("SELECT uuidv7() AS id")).fetchone()
                )["id"]
                frame = Dispatch(
                    type="dispatch",
                    dispatch_id=dispatch_id,
                    operation="update",
                    task_id=task_id,
                    agent_id=current.agent_id,
                    role=current.role,
                    source_entry_id=event["id"],
                    source_sequence=sequence,
                    target_start_dispatch_id=current.dispatch_id,
                    payload=request.payload,
                    history=[await history_entry(connection, task_id, event["id"])],
                )
                await connection.execute(
                    "INSERT INTO formation.dispatch "
                    "(id,task_id,agent_id,node_id,role_id,source_entry_id,body) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (
                        dispatch_id,
                        task_id,
                        current.agent_id,
                        task["active_node_id"],
                        task["active_role_id"],
                        event["id"],
                        Jsonb(frame.model_dump(mode="json")),
                    ),
                )
        body = {
            "task_id": str(task_id),
            "entry_id": str(event["id"]),
            "sequence": sequence,
            "status": task["status"],
        }
        await receipt.finish(connection, 201, body)
        return 201, body
