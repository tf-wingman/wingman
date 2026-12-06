"""Formation owns Project writes and reads only Hangar's explicit instance projection."""

import hashlib
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, field_validator, model_validator
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, Reference, WireModel

MEMBERSHIP_LOCK = 744931602


class Resource(WireModel):
    kind: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=200)
    reference: str = Field(min_length=1)

    @field_validator("kind", "label")
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("Resource kind and label cannot be blank")
        return value

    @field_validator("reference")
    @classmethod
    def no_credentials(cls, value):
        parsed = urlsplit(value)
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("Use a resource reference without embedded credentials")
        return value


class ProjectCreate(WireModel):
    actor: Actor
    project_id: UUID
    name: str = Field(min_length=1, max_length=200)
    workspace: str
    project_manager_id: UUID
    resources: list[Resource] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def valid_project(self):
        if self.actor.kind != "agent" or self.actor.id is None:
            raise ValueError("A Wingman or Coordinator instance creates the Project")
        if not self.name.strip():
            raise ValueError("Project name cannot be blank")
        if not PurePosixPath(self.workspace).is_absolute():
            raise ValueError("Use an absolute workspace directory")
        return self


class ProjectView(WireModel):
    id: UUID
    name: str
    workspace: str
    project_manager: Reference
    task_count: int
    resources: list[Resource]
    library_id: UUID


async def read(connection, project_id=None, *, q=None):
    rows = await (
        await connection.execute(
            "SELECT p.*,a.label AS manager_label,l.id AS library_id,"
            "(SELECT count(*) FROM formation.task t WHERE t.project_id=p.id) AS task_count "
            "FROM formation.project p "
            "JOIN hangar.formation_instance a ON a.id=p.project_manager_id "
            "JOIN formation.library l ON l.project_id=p.id "
            "WHERE (%s::uuid IS NULL OR p.id=%s) "
            "AND (%s::text IS NULL OR p.name ILIKE '%%' || %s || '%%') "
            "ORDER BY p.created_at DESC,p.id DESC",
            (project_id, project_id, q, q),
        )
    ).fetchall()
    result = []
    for row in rows:
        resources = await (
            await connection.execute(
                "SELECT kind,label,reference FROM formation.project_resource "
                "WHERE project_id=%s ORDER BY position",
                (row["id"],),
            )
        ).fetchall()
        result.append(
            ProjectView(
                id=row["id"],
                name=row["name"],
                workspace=row["workspace"],
                project_manager={"id": row["project_manager_id"], "label": row["manager_label"]},
                task_count=row["task_count"],
                resources=resources,
                library_id=row["library_id"],
            ).model_dump(mode="json")
        )
    if project_id and not result:
        raise ApiError(404, "unknown_project", "Project ID is unknown")
    return result[0] if project_id else result


async def create(database, request, key):
    receipt = Receipt(
        database, request.actor, "create_project", key, request.model_dump(mode="json")
    )
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        project_lock = int.from_bytes(
            hashlib.sha256(f"project:{request.project_id}".encode()).digest()[:8], signed=True
        )
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (project_lock,))
        agents = await (
            await connection.execute(
                "SELECT * FROM hangar.formation_instance WHERE id=ANY(%s)",
                ([request.actor.id, request.project_manager_id],),
            )
        ).fetchall()
        by_id = {agent["id"]: agent for agent in agents}
        creator, manager = by_id.get(request.actor.id), by_id.get(request.project_manager_id)
        if not creator or creator["base_group_id"] not in (1, 2) or creator["ended_at"]:
            raise ApiError(
                409, "invalid_project_creator", "Wingman or a Coordinator creates Projects"
            )
        if (
            not manager
            or manager["base_group_id"] != 3
            or manager["ended_at"]
            or manager["project_id"] != request.project_id
            or manager["cluster_id"] != creator["cluster_id"]
            or not manager["provider_thread_ref"]
        ):
            raise ApiError(
                409, "invalid_project_manager", "Reserve a live Project Manager for this Project ID"
            )
        if any(agent["spawning_fenced"] or agent["node_retired_at"] for agent in agents):
            raise ApiError(409, "node_fenced", "A participating node is unavailable for new work")
        duplicate = await (
            await connection.execute(
                "SELECT id FROM formation.project WHERE id=%s OR project_manager_id=%s",
                (request.project_id, request.project_manager_id),
            )
        ).fetchone()
        if duplicate:
            raise ApiError(409, "project_exists", "Project or manager binding already exists")
        await connection.execute(
            "INSERT INTO formation.project (id,name,workspace,project_manager_id,creator_id) "
            "VALUES (%s,%s,%s,%s,%s)",
            (
                request.project_id,
                request.name,
                request.workspace,
                request.project_manager_id,
                request.actor.id,
            ),
        )
        await connection.execute(
            "INSERT INTO formation.library (project_id) VALUES (%s)", (request.project_id,)
        )
        for position, resource in enumerate(request.resources):
            await connection.execute(
                "INSERT INTO formation.project_resource (project_id,kind,label,reference,position) "
                "VALUES (%s,%s,%s,%s,%s)",
                (request.project_id, resource.kind, resource.label, resource.reference, position),
            )
        body = await read(connection, request.project_id)
        await receipt.finish(connection, 201, body)
        return 201, body
