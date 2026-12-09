"""Persist requests to the Project's designated manager and dispatch them through Formation."""

from uuid import UUID, uuid7

from psycopg.types.json import Jsonb
from pydantic import Field
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, AppendagePayload, WireModel
from wingman_wire.protocol import ProjectRequest

from formation.project.record import MEMBERSHIP_LOCK
from formation.scheduling_dispatch.retirement import require_unfenced
from formation.task.create import check_files


class ProjectRequestInput(WireModel):
    actor: Actor
    source_conversation_ref: UUID | None = None
    payload: AppendagePayload


class ProjectRequestView(WireModel):
    request_id: UUID
    project_id: UUID
    manager_id: UUID
    dispatch_id: UUID
    state: str
    conversation_id: UUID | None = None
    input_entry_id: UUID | None = None
    output_entry_id: UUID | None = None
    error_code: str | None = None
    task_ids: list[UUID] = Field(default_factory=list)


async def read(connection, project_id, request_id=None):
    rows = await (
        await connection.execute(
            "SELECT p.id AS request_id,p.project_id,p.manager_id,p.id AS dispatch_id,"
            "COALESCE(t.state,CASE WHEN a.ended_at IS NOT NULL OR a.node_retired_at IS NOT NULL "
            "THEN 'unavailable' ELSE 'queued' END) AS state,"
            "t.conversation_id,t.input_entry_id,t.output_entry_id,t.error_code,"
            "ARRAY(SELECT id FROM formation.task WHERE project_request_id=p.id "
            "ORDER BY created_at,id) AS task_ids "
            "FROM formation.project_request p "
            "JOIN hangar.formation_instance a ON a.id=p.manager_id "
            "LEFT JOIN hangar.project_request_turn t "
            "ON t.request_id=p.id AND t.instance_id=p.manager_id "
            "WHERE p.project_id=%s AND (%s::uuid IS NULL OR p.id=%s) "
            "ORDER BY p.created_at DESC,p.id DESC",
            (project_id, request_id, request_id),
        )
    ).fetchall()
    views = [ProjectRequestView.model_validate(row) for row in rows]
    if request_id is None:
        return [view.model_dump(mode="json") for view in views]
    if not views:
        raise ApiError(404, "unknown_project_request", "No request belongs to this Project")
    return views[0]


async def create(database, settings, project_id, body, key):
    if body.actor.kind not in ("commander", "agent"):
        raise ApiError(
            422, "invalid_actor", "Only the Commander or an administrator submits requests"
        )
    if not body.payload.comment.strip() and not body.payload.attachments:
        raise ApiError(422, "empty_request", "Supply text or an attachment")
    receipt = Receipt(
        database,
        body.actor,
        "project_request",
        key,
        {"project_id": str(project_id), "body": body.model_dump(mode="json")},
    )
    async with database.transaction() as connection:
        previous = await receipt.lookup(connection)
    if previous:
        return previous
    await check_files(settings, body.payload.attachments)
    async with database.transaction() as connection:
        previous = await receipt.begin(connection)
        if previous:
            return previous
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        manager = await (
            await connection.execute(
                "SELECT a.* FROM formation.project p JOIN hangar.formation_instance a "
                "ON p.project_manager_id=a.id WHERE p.id=%s",
                (project_id,),
            )
        ).fetchone()
        if not manager:
            raise ApiError(404, "unknown_project", "Project ID is unknown")
        if manager["ended_at"] or manager["node_retired_at"] or manager["spawning_fenced"]:
            raise ApiError(409, "manager_unavailable", "This Project has an unavailable manager")
        await require_unfenced(connection, manager["node_id"])
        if body.actor.kind == "agent":
            allowed = await (
                await connection.execute(
                    "SELECT 1 FROM hangar.formation_instance WHERE id=%s AND cluster_id=%s "
                    "AND base_group_id IN (1,2) AND ended_at IS NULL",
                    (body.actor.id, manager["cluster_id"]),
                )
            ).fetchone()
            if not allowed:
                raise ApiError(
                    409, "invalid_actor", "Use an administrator from this Project's cluster"
                )
        request = ProjectRequest(
            type="project_request",
            request_id=uuid7(),
            project_id=project_id,
            manager_id=manager["id"],
            **body.model_dump(),
        )
        await connection.execute(
            "INSERT INTO formation.project_request (id,project_id,manager_id,node_id,body) "
            "VALUES (%s,%s,%s,%s,%s)",
            (
                request.request_id,
                project_id,
                request.manager_id,
                manager["node_id"],
                Jsonb(request.model_dump(mode="json")),
            ),
        )
        view = await read(connection, project_id, request.request_id)
        result = view.model_dump(mode="json")
        await receipt.finish(connection, 202, result)
        return 202, result


async def ready(database, peers):
    if not peers:
        return []
    async with database.transaction() as connection:
        rows = await (
            await connection.execute(
                "SELECT DISTINCT ON (p.manager_id) p.node_id,p.body,r.generation "
                "FROM formation.project_request p "
                "JOIN formation.runtime_node r ON r.node_id=p.node_id "
                "JOIN formation.registered_instance i ON i.agent_id=p.manager_id "
                "AND i.generation=r.generation AND i.registration_id=r.registration_id "
                "JOIN hangar.formation_instance a ON a.id=p.manager_id "
                "WHERE p.node_id=ANY(%s) AND r.disconnected_at IS NULL "
                "AND i.deleted_at IS NULL AND i.thread_state='available' AND a.status_id=2 "
                "AND a.node_retired_at IS NULL AND NOT a.spawning_fenced "
                "AND NOT EXISTS (SELECT 1 FROM formation.retirement_fence f "
                "WHERE f.node_id=p.node_id AND f.state_id=1) "
                "AND NOT EXISTS (SELECT 1 FROM hangar.project_request_turn t "
                "WHERE t.request_id=p.id AND t.instance_id=p.manager_id) "
                "ORDER BY p.manager_id,p.created_at,p.id LIMIT 100",
                (list(peers),),
            )
        ).fetchall()
    return [
        (r["node_id"], r["generation"], r["body"])
        for r in rows
        if peers.get(r["node_id"]) == r["generation"]
    ]
