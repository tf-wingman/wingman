"""Idempotent storage of approved, expiring node probes."""

from datetime import UTC, datetime, timedelta

from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError

from hangar.agent_registry.ssh import HostKey


def actor_key(actor):
    return f"{actor.kind}:{actor.id or ''}"


class NodeCommands:
    def __init__(self, directory, preflight):
        self.directory = directory
        self.preflight = preflight
        self.database = directory.database
        self.settings = directory.settings

    async def pinned_key(self, connection, host, port):
        return await (
            await connection.execute(
                "SELECT * FROM hangar.ssh_host_key WHERE cluster_id=%s AND host=%s AND port=%s",
                (self.settings.cluster_id, host, port),
            )
        ).fetchone()

    async def require_member(self, connection):
        row = await (
            await connection.execute(
                "SELECT id FROM hangar.node WHERE id=%s AND cluster_id=%s AND deleted_at IS NULL "
                "AND NOT spawning_fenced",
                (self.settings.node_id, self.settings.cluster_id),
            )
        ).fetchone()
        if row is None:
            raise ApiError(409, "node_not_member", "The local node is not an active cluster member")

    async def probe(self, request, key):
        receipt = Receipt(
            self.database, request.actor, "probe_node", key, request.model_dump(mode="json")
        )
        async with self.database.transaction() as connection:
            replay = await receipt.begin(connection)
            if replay:
                return replay
            await self.require_member(connection)
            pinned = await self.pinned_key(connection, request.host, request.port)
            host_key, installed = await self.preflight.inspect(
                request,
                pinned=HostKey(pinned["algorithm"], pinned["public_key"]) if pinned else None,
            )
            if installed is None:
                body = {"state": "confirmation_required", "fingerprint": host_key.fingerprint}
            else:
                await connection.execute(
                    "INSERT INTO hangar.ssh_host_key "
                    "(cluster_id,host,port,algorithm,public_key,fingerprint) "
                    "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (cluster_id,host,port) DO NOTHING",
                    (
                        self.settings.cluster_id,
                        request.host,
                        request.port,
                        host_key.algorithm,
                        host_key.public_key,
                        host_key.fingerprint,
                    ),
                )
                pinned = await self.pinned_key(connection, request.host, request.port)
                if (pinned["algorithm"], pinned["public_key"]) != (
                    host_key.algorithm,
                    host_key.public_key,
                ):
                    raise ApiError(
                        409, "ssh_key_changed", "A different SSH host key was already pinned"
                    )
                at = datetime.now(UTC)
                expires = at + timedelta(minutes=5)
                row = await (
                    await connection.execute(
                        "INSERT INTO hangar.node_probe "
                        "(cluster_id,actor_key,ssh_user,ssh_host,ssh_port,identity_ref,identity_host,"
                        "https_base,host_key_id,target_node_id,api_major,verified_at,expires_at) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                        (
                            self.settings.cluster_id,
                            actor_key(request.actor),
                            request.user,
                            request.host,
                            request.port,
                            request.identity_ref,
                            installed.host,
                            request.https_base,
                            pinned["id"],
                            installed.id,
                            installed.api_major,
                            at,
                            expires,
                        ),
                    )
                ).fetchone()
                body = {
                    "state": "verified",
                    "probe_id": str(row["id"]),
                    "expires_at": expires.isoformat(),
                    "fingerprint": host_key.fingerprint,
                    "node_identity": installed.model_dump(mode="json"),
                    "cluster_id": str(installed.cluster_id),
                    "api_major": installed.api_major,
                    "installed": True,
                    "https_reachable": True,
                }
            await receipt.finish(connection, 200, body)
            return 200, body
