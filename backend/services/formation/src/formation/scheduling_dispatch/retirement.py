"""Hold placement and dispatch while Hangar checks and commits membership removal."""

from typing import Literal
from uuid import UUID

from pydantic import Field
from wingman_wire.errors import ApiError
from wingman_wire.models import Blocker, WireModel

from formation.project.record import MEMBERSHIP_LOCK
from formation.task.thread_loss import remaining_roles


class FenceRequest(WireModel):
    membership_revision: int = Field(ge=1)


class FenceResult(FenceRequest):
    operation_id: UUID
    node_id: UUID
    state: Literal["fenced", "released", "committed"]
    blockers: list[Blocker]


async def require_unfenced(connection, node_id):
    held = await (
        await connection.execute(
            "SELECT id FROM formation.retirement_fence WHERE node_id=%s AND state_id=1",
            (node_id,),
        )
    ).fetchone()
    if held:
        raise ApiError(409, "node_fenced", "Formation fenced this node for membership removal")


async def blockers(connection, node_id):
    tasks = await (
        await connection.execute(
            "SELECT t.id,t.status_id,t.paused_status_id,"
            "t.original_payload->>'title' AS label,u.prior_status_id AS stop_prior_status,"
            "array_agg(DISTINCT r.code) AS roles FROM formation.worker_binding b "
            "JOIN formation.task_role a ON a.worker_binding_id=b.id "
            "JOIN formation.worker_role r ON r.id=a.role_id "
            "JOIN formation.task t ON t.id=b.task_id "
            "LEFT JOIN formation.task_stop u ON u.id=t.current_stop_id "
            "WHERE b.node_id=%s AND t.status_id NOT IN (9,10,11,13) "
            "GROUP BY t.id,u.prior_status_id ORDER BY t.id",
            (node_id,),
        )
    ).fetchall()
    result = [
        {"kind": "task", "id": str(task["id"]), "label": task["label"]}
        for task in tasks
        if remaining_roles(task).intersection(task["roles"])
    ]
    for table, query in [
        (
            "notice",
            "SELECT d.id,t.original_payload->>'title' AS label FROM formation.task_notice d "
            "JOIN formation.task t ON t.id=d.task_id "
            "WHERE d.node_id=%s AND d.state_id IN (1,2,3,5) ORDER BY d.id",
        ),
        (
            "dispatch",
            "SELECT d.id,t.original_payload->>'title' AS label FROM formation.dispatch d "
            "JOIN formation.task t ON t.id=d.task_id "
            "WHERE d.node_id=%s AND d.state_id NOT IN (4,7) "
            "AND (t.active_dispatch_id=d.id OR (d.operation='update' "
            "AND t.active_dispatch_id=d.target_start_dispatch_id)) ORDER BY d.id",
        ),
        (
            "stop",
            "SELECT id,'Execution stop awaits confirmation' AS label FROM formation.task_stop "
            "WHERE node_id=%s AND state_id<>2 AND body IS NOT NULL ORDER BY id",
        ),
    ]:
        rows = await (await connection.execute(query, (node_id,))).fetchall()
        result.extend({"kind": table, "id": str(row["id"]), "label": row["label"]} for row in rows)
    return result


async def representation(connection, row):
    return {
        "operation_id": str(row["id"]),
        "node_id": str(row["node_id"]),
        "membership_revision": row["membership_revision"],
        "state": {1: "fenced", 2: "released", 3: "committed"}[row["state_id"]],
        "blockers": await blockers(connection, row["node_id"]) if row["state_id"] == 1 else [],
    }


async def fence(database, node_id, operation_id, request):
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMBERSHIP_LOCK,))
        prior = await (
            await connection.execute(
                "SELECT * FROM formation.retirement_fence WHERE id=%s FOR UPDATE", (operation_id,)
            )
        ).fetchone()
        if prior:
            if (
                prior["node_id"] != node_id
                or prior["membership_revision"] != request.membership_revision
            ):
                raise ApiError(
                    409, "retirement_conflict", "Operation ID identifies another removal"
                )
            return await representation(connection, prior)
        node = await (
            await connection.execute("SELECT * FROM hangar.formation_node WHERE id=%s", (node_id,))
        ).fetchone()
        if not node or node["deleted_at"]:
            raise ApiError(404, "unknown_node", "Only an existing member can prepare removal")
        if node["role_id"] == 1:
            raise ApiError(409, "protected_main", "The Main node cannot be removed")
        if not node["spawning_fenced"]:
            raise ApiError(
                409, "node_not_fenced", "Hangar must fence spawning before preparing removal"
            )
        await require_unfenced(connection, node_id)
        row = await (
            await connection.execute(
                "INSERT INTO formation.retirement_fence (id,node_id,membership_revision) "
                "VALUES (%s,%s,%s) RETURNING *",
                (operation_id, node_id, request.membership_revision),
            )
        ).fetchone()
        return await representation(connection, row)


async def finish(database, node_id, operation_id, *, committed):
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMBERSHIP_LOCK,))
        row = await (
            await connection.execute(
                "SELECT * FROM formation.retirement_fence WHERE id=%s AND node_id=%s FOR UPDATE",
                (operation_id, node_id),
            )
        ).fetchone()
        if not row:
            raise ApiError(404, "unknown_retirement", "No matching removal operation exists")
        if row["state_id"] == 3 or (row["state_id"] == 2 and not committed):
            return await representation(connection, row)
        if committed:
            if row["state_id"] == 2:
                raise ApiError(409, "retirement_released", "A released fence cannot commit removal")
            node = await (
                await connection.execute(
                    "SELECT deleted_at FROM hangar.formation_node WHERE id=%s", (node_id,)
                )
            ).fetchone()
            if node["deleted_at"] is None:
                raise ApiError(
                    409, "node_not_retired", "Hangar has not committed membership removal"
                )
        await connection.execute(
            "UPDATE formation.retirement_fence SET state_id=%s,updated_at=clock_timestamp() "
            "WHERE id=%s",
            (3 if committed else 2, operation_id),
        )
        row["state_id"] = 3 if committed else 2
        return await representation(connection, row)
