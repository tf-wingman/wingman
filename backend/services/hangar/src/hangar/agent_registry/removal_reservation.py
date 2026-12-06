"""Commit removal identity and the local spawn fence before any Formation request."""

from pydantic import model_validator
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, WireModel

from hangar.agent_registry.removal_blockers import local_blockers

MEMBERSHIP_LOCK = 744931602


class RemoveNode(WireModel):
    actor: Actor

    @model_validator(mode="after")
    def explicit_actor(self):
        if self.actor.kind == "system":
            raise ValueError("Removal requires the Commander or an agent")
        return self


async def prepare(directory, node_id, request, key, if_match):
    database, settings = directory.database, directory.settings
    receipt = Receipt(
        database,
        request.actor,
        "remove_node",
        key,
        {
            "node_id": str(node_id),
            "body": request.model_dump(mode="json"),
            "if_match": if_match,
        },
    )
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMBERSHIP_LOCK,))
        local = await (
            await connection.execute(
                "SELECT id FROM hangar.node WHERE id=%s AND cluster_id=%s "
                "AND deleted_at IS NULL AND NOT spawning_fenced",
                (settings.node_id, settings.cluster_id),
            )
        ).fetchone()
        if not local:
            raise ApiError(409, "node_not_member", "The receiving node is not an active member")
        revision = await directory.membership_revision(connection)
        if if_match != f'"membership-{revision}"':
            raise ApiError(
                412,
                "membership_changed",
                "Refresh membership before removing a node",
                current_revision=revision,
            )
        target = await (
            await connection.execute(
                "SELECT * FROM hangar.node WHERE id=%s AND cluster_id=%s FOR UPDATE",
                (node_id, settings.cluster_id),
            )
        ).fetchone()
        if not target:
            raise ApiError(404, "unknown_node", "Node does not belong to this cluster")
        if target["deleted_at"]:
            raise ApiError(409, "node_retired", "Node membership was already retired")
        if target["removal_operation_id"] or target["spawning_fenced"]:
            raise ApiError(
                409, "removal_pending", "A node removal or spawn fence is already active"
            )
        blockers = await local_blockers(connection, node_id)
        if blockers:
            raise ApiError(
                409,
                "node_removal_blocked",
                "Outstanding work prevents node removal",
                blockers=blockers,
            )
        operation = await (
            await connection.execute(
                "INSERT INTO hangar.node_retirement "
                "(node_id,operation_receipt_id,membership_revision) VALUES (%s,%s,%s) RETURNING id",
                (node_id, receipt.id, revision),
            )
        ).fetchone()
        await connection.execute(
            "UPDATE hangar.node SET spawning_fenced=true,removal_operation_id=%s,"
            "updated_at=clock_timestamp() WHERE id=%s",
            (operation["id"], node_id),
        )
        body = {"operation_id": str(operation["id"]), "node_id": str(node_id), "state": "pending"}
        await receipt.finish(connection, 202, body)
        return 202, body
