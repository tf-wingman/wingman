"""Only the current node connection can atomically publish a complete registration."""

from uuid import uuid4

from psycopg.types.json import Jsonb
from wingman_wire import API_MAJOR
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Register, Registered

from formation.project.record import MEMBERSHIP_LOCK
from formation.scheduling_dispatch.retirement import require_unfenced

GROUP = {1: "wingman", 2: "coordinator", 3: "project_manager", 4: "drone"}


async def connect(database, node_id):
    generation = uuid4()
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        await require_unfenced(connection, node_id)
        node = await (
            await connection.execute(
                "SELECT * FROM hangar.formation_node WHERE id=%s AND deleted_at IS NULL "
                "AND NOT spawning_fenced",
                (node_id,),
            )
        ).fetchone()
        if not node:
            raise ApiError(409, "node_not_available", "Only a registered unfenced node can connect")
        await connection.execute(
            "INSERT INTO formation.runtime_node (node_id,generation) VALUES (%s,%s) "
            "ON CONFLICT (node_id) DO UPDATE SET "
            "generation=EXCLUDED.generation,registration_id=NULL,"
            "pending_registration_id=NULL,"
            "connected_at=clock_timestamp(),disconnected_at=NULL,updated_at=clock_timestamp()",
            (node_id, generation),
        )
    return generation, node["cluster_id"]


async def disconnect(database, node_id, generation):
    async with database.transaction() as connection:
        await connection.execute(
            "UPDATE formation.runtime_node SET "
            "disconnected_at=clock_timestamp(),updated_at=clock_timestamp() "
            "WHERE node_id=%s AND generation=%s",
            (node_id, generation),
        )


async def register(database, node_id, generation, frame: Register):
    if frame.node_id != node_id or frame.protocol_major != API_MAJOR:
        raise ApiError(409, "registration_mismatch", "Registration node or protocol does not match")
    if frame.part >= 10000:
        raise ApiError(422, "registration_too_large", "Registration contains too many parts")
    body = frame.model_dump(mode="json")
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        await require_unfenced(connection, node_id)
        current = await (
            await connection.execute(
                "SELECT r.*,n.cluster_id,n.deleted_at,n.spawning_fenced FROM "
                "formation.runtime_node r "
                "JOIN hangar.formation_node n ON n.id=r.node_id WHERE r.node_id=%s FOR UPDATE OF r",
                (node_id,),
            )
        ).fetchone()
        if (
            not current
            or current["generation"] != generation
            or current["disconnected_at"]
            or current["deleted_at"]
            or current["spawning_fenced"]
        ):
            raise ApiError(409, "connection_replaced", "This connection is no longer current")
        if frame.cluster_id != current["cluster_id"]:
            raise ApiError(409, "registration_mismatch", "Registration belongs to another cluster")
        if current["pending_registration_id"] != frame.registration_id:
            prior = await (
                await connection.execute(
                    "SELECT id FROM formation.registration_batch "
                    "WHERE node_id=%s AND generation=%s AND registration_id=%s LIMIT 1",
                    (node_id, generation, frame.registration_id),
                )
            ).fetchone()
            if prior:
                raise ApiError(
                    409, "registration_replaced", "A newer snapshot superseded this registration"
                )
            await connection.execute(
                "UPDATE formation.runtime_node SET pending_registration_id=%s WHERE node_id=%s",
                (frame.registration_id, node_id),
            )
        await connection.execute(
            "INSERT INTO formation.registration_batch "
            "(node_id,generation,registration_id,part,final,body) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT "
            "(node_id,generation,registration_id,part) DO NOTHING",
            (node_id, generation, frame.registration_id, frame.part, frame.final, Jsonb(body)),
        )
        parts = await (
            await connection.execute(
                "SELECT part,final,body FROM formation.registration_batch "
                "WHERE node_id=%s AND generation=%s AND registration_id=%s ORDER BY part",
                (node_id, generation, frame.registration_id),
            )
        ).fetchall()
        if next(part["body"] for part in parts if part["part"] == frame.part) != body:
            raise ApiError(
                409, "registration_conflict", "A registration part cannot change on retry"
            )
        finals = [part["part"] for part in parts if part["final"]]
        if len(finals) > 1 or (finals and parts[-1]["part"] > finals[0]):
            raise ApiError(409, "registration_conflict", "Registration has conflicting final parts")
        if not finals or [part["part"] for part in parts] != list(range(finals[0] + 1)):
            return None
        instances = [item for part in parts for item in part["body"]["instances"]]
        ids = [item["agent_id"] for item in instances]
        if len(set(ids)) != len(ids):
            raise ApiError(
                409, "registration_conflict", "An instance cannot appear twice in a snapshot"
            )
        owned = await (
            await connection.execute(
                "SELECT id,base_group_id FROM hangar.formation_instance WHERE "
                "node_id=%s AND id=ANY(%s::uuid[])",
                (node_id, ids),
            )
        ).fetchall()
        owned_by_id = {str(row["id"]): row for row in owned}
        if any(
            item["agent_id"] not in owned_by_id
            or GROUP[owned_by_id[item["agent_id"]]["base_group_id"]] != item["base_group"]
            for item in instances
        ):
            raise ApiError(
                409,
                "registration_mismatch",
                "Snapshot contains an instance owned elsewhere or in another group",
            )
        if current["registration_id"] == frame.registration_id:
            return Registered(
                type="registered",
                registration_id=frame.registration_id,
                generation=generation,
                accepted_count=len(ids),
            )
        await connection.execute(
            "UPDATE formation.registered_instance SET "
            "deleted_at=clock_timestamp(),updated_at=clock_timestamp() "
            "WHERE node_id=%s AND deleted_at IS NULL AND NOT (agent_id=ANY(%s::uuid[]))",
            (node_id, ids),
        )
        for item in instances:
            await connection.execute(
                "INSERT INTO formation.registered_instance "
                "(agent_id,node_id,generation,registration_id,reported_status,thread_state) "
                "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (agent_id) DO UPDATE "
                "SET generation=EXCLUDED.generation,registration_id=EXCLUDED.registration_id,"
                "reported_status=EXCLUDED.reported_status,thread_state=EXCLUDED.thread_state,"
                "deleted_at=NULL,updated_at=clock_timestamp()",
                (
                    item["agent_id"],
                    node_id,
                    generation,
                    frame.registration_id,
                    item["status"],
                    item["thread_state"],
                ),
            )
        await connection.execute(
            "UPDATE formation.runtime_node SET "
            "registration_id=%s,updated_at=clock_timestamp() WHERE node_id=%s",
            (frame.registration_id, node_id),
        )
        return Registered(
            type="registered",
            registration_id=frame.registration_id,
            generation=generation,
            accepted_count=len(ids),
        )
