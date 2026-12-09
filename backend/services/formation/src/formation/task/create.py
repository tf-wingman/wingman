"""Task creation claims every distinct worker and commits its first dispatch atomically."""

from uuid import UUID

import httpx
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from wingman_wire.client import ServiceClient, ServiceMismatch
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.locking import worker_binding_lock
from wingman_wire.models import Actor, TaskPayload, WireModel
from wingman_wire.protocol import Dispatch

from formation.project.record import MEMBERSHIP_LOCK
from formation.scheduling_dispatch.retirement import require_unfenced


class TaskCreate(WireModel):
    actor: Actor
    project_id: UUID
    creator_id: UUID
    assignee_id: UUID
    tester_id: UUID | None
    fixer_id: UUID | None
    related_task_ids: list[UUID] = Field(default_factory=list)
    payload: TaskPayload
    project_request_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def fixed_roles(self):
        if self.actor.kind != "agent" or self.actor.id != self.creator_id:
            raise ValueError("The creating agent is the immutable Creator")
        if (self.tester_id is None) != (self.fixer_id is None):
            raise ValueError("Tester and Fixer must both be set or both be null")
        if len(set(self.related_task_ids)) != len(self.related_task_ids):
            raise ValueError("Related Task IDs cannot repeat")
        return self


async def check_files(settings, attachments):
    if not attachments:
        return
    if not settings.file_store_url:
        raise ApiError(503, "file_store_unavailable", "Configure File Store before attaching files")
    try:
        async with ServiceClient(
            settings.file_store_url,
            "file_store",
            ca_file=settings.tls.ca_file,
            allow_insecure_http=settings.allow_insecure_http,
        ) as peer:
            for attachment in attachments:
                response = await peer.http.get(f"files/{attachment.hash}")
                if response.status_code == 404:
                    raise ApiError(
                        422, "unknown_file", "Store each attachment before using its hash"
                    )
                response.raise_for_status()
                if response.json().get("availability") != "available":
                    raise ApiError(
                        409, "file_unavailable", "An attachment is unavailable from File Store"
                    )
    except (httpx.HTTPError, ServiceMismatch, ValueError) as error:
        raise ApiError(
            503,
            "file_store_unavailable",
            "File Store could not confirm the attachments",
            retryable=True,
        ) from error


async def create(database, settings, request: TaskCreate, key):
    receipt = Receipt(database, request.actor, "create_task", key, request.model_dump(mode="json"))
    async with database.transaction() as connection:
        replay = await receipt.lookup(connection)
    if replay:
        return replay
    await check_files(settings, request.payload.attachments)
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        body = await create_locked(connection, request)
        await receipt.finish(connection, 201, body)
        return 201, body


async def create_locked(connection, request: TaskCreate):
    """Claim fresh workers in the caller's transaction, including successor creation."""
    worker_ids = sorted({request.assignee_id, request.tester_id, request.fixer_id} - {None})
    await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
    for agent_id in worker_ids:
        await connection.execute(
            "SELECT pg_advisory_xact_lock(%s)", (worker_binding_lock(agent_id),)
        )
    project = await (
        await connection.execute(
            "SELECT p.*,a.cluster_id FROM formation.project p JOIN hangar.formation_instance a "
            "ON a.id=p.project_manager_id WHERE p.id=%s",
            (request.project_id,),
        )
    ).fetchone()
    if not project:
        raise ApiError(404, "unknown_project", "Create the Project before creating its Tasks")
    agents = await (
        await connection.execute(
            "SELECT a.*,n.ssh_user,n.identity_host FROM hangar.formation_instance a "
            "JOIN hangar.formation_node n ON n.id=a.node_id WHERE a.id=ANY(%s)",
            (worker_ids + [request.creator_id],),
        )
    ).fetchall()
    by_id = {agent["id"]: agent for agent in agents}
    creator = by_id.get(request.creator_id)
    if not creator or creator["ended_at"] or creator["cluster_id"] != project["cluster_id"]:
        raise ApiError(
            409, "invalid_creator", "Creator must be a live agent in the Project cluster"
        )
    if request.project_request_id:
        project_request = await (
            await connection.execute(
                "SELECT 1 FROM formation.project_request WHERE id=%s AND project_id=%s "
                "AND manager_id=%s",
                (request.project_request_id, request.project_id, request.creator_id),
            )
        ).fetchone()
        if not project_request:
            raise ApiError(409, "project_request_mismatch", "Use your own Project request")
    for agent_id in worker_ids:
        agent = by_id.get(agent_id)
        if (
            not agent
            or agent["base_group_id"] != 4
            or agent["ended_at"]
            or agent["status_id"] != 2
            or not agent["provider_thread_ref"]
        ):
            raise ApiError(409, "invalid_worker", "Every worker role requires a live bound Drone")
        if (
            agent["cluster_id"] != project["cluster_id"]
            or agent["workspace"] != project["workspace"]
        ):
            raise ApiError(
                409, "worker_project_mismatch", "Workers use the Project cluster and workspace"
            )
        if agent["spawning_fenced"] or agent["node_retired_at"]:
            raise ApiError(409, "node_fenced", "A worker node is fenced for new assignments")
        await require_unfenced(connection, agent["node_id"])
    prior = await (
        await connection.execute(
            "SELECT agent_id FROM formation.worker_binding WHERE agent_id=ANY(%s)",
            (worker_ids,),
        )
    ).fetchone()
    if prior:
        raise ApiError(409, "worker_already_assigned", "A Drone has a permanent worker assignment")
    if request.related_task_ids:
        existing = await (
            await connection.execute(
                "SELECT id FROM formation.task WHERE id=ANY(%s)", (request.related_task_ids,)
            )
        ).fetchall()
        if len(existing) != len(request.related_task_ids):
            raise ApiError(422, "unknown_related_task", "Related Task IDs must already exist")
    task = await (
        await connection.execute(
            "INSERT INTO formation.task "
            "(project_id,creator_id,testing_required,original_payload,effective_payload,"
            "project_request_id) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            (
                request.project_id,
                request.creator_id,
                request.tester_id is not None,
                Jsonb(request.payload.model_dump(mode="json")),
                Jsonb(request.payload.model_dump(mode="json")),
                request.project_request_id,
            ),
        )
    ).fetchone()
    task_id = task["id"]
    for position, related in enumerate(request.related_task_ids):
        await connection.execute(
            "INSERT INTO formation.related_task_in_task (task_id,related_task_id,position) "
            "VALUES (%s,%s,%s)",
            (task_id, related, position),
        )
    bindings = {}
    for agent_id in worker_ids:
        agent = by_id[agent_id]
        binding = await (
            await connection.execute(
                "INSERT INTO formation.worker_binding "
                "(task_id,agent_id,node_id,agent_label,node_label) "
                "VALUES (%s,%s,%s,%s,%s) RETURNING id",
                (
                    task_id,
                    agent_id,
                    agent["node_id"],
                    agent["label"],
                    f"{agent['ssh_user']}@{agent['identity_host']}",
                ),
            )
        ).fetchone()
        bindings[agent_id] = binding["id"]
    for role_id, agent_id in [
        (1, request.assignee_id),
        (2, request.tester_id),
        (3, request.fixer_id),
    ]:
        if agent_id:
            await connection.execute(
                "INSERT INTO formation.task_role (task_id,role_id,worker_binding_id) "
                "VALUES (%s,%s,%s)",
                (task_id, role_id, bindings[agent_id]),
            )
    entry = await (
        await connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,to_status_id,payload) "
            "VALUES (%s,1,1,2,%s,1,%s) RETURNING id",
            (task_id, request.creator_id, Jsonb(request.payload.model_dump(mode="json"))),
        )
    ).fetchone()
    for position, attachment in enumerate(request.payload.attachments):
        await connection.execute(
            "INSERT INTO formation.task_attachment (task_entry_id,hash,filename,position) "
            "VALUES (%s,%s,%s,%s)",
            (entry["id"], attachment.hash, attachment.filename, position),
        )
    dispatch_id = (await (await connection.execute("SELECT uuidv7() AS id")).fetchone())["id"]
    dispatch = Dispatch(
        type="dispatch",
        dispatch_id=dispatch_id,
        operation="start",
        task_id=task_id,
        agent_id=request.assignee_id,
        role="assignee",
        source_entry_id=entry["id"],
        source_sequence=1,
        payload=request.payload,
    )
    await connection.execute(
        "INSERT INTO formation.dispatch "
        "(id,task_id,agent_id,node_id,role_id,source_entry_id,body) "
        "VALUES (%s,%s,%s,%s,1,%s,%s)",
        (
            dispatch_id,
            task_id,
            request.assignee_id,
            by_id[request.assignee_id]["node_id"],
            entry["id"],
            Jsonb(dispatch.model_dump(mode="json")),
        ),
    )
    await connection.execute(
        "UPDATE formation.task SET latest_sequence=1,active_dispatch_id=%s WHERE id=%s",
        (dispatch_id, task_id),
    )
    body = {
        "task_id": str(task_id),
        "entry_id": str(entry["id"]),
        "sequence": 1,
        "status": "created",
        "dispatch_id": str(dispatch_id),
    }
    return body
