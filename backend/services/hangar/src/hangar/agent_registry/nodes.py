"""Stored membership is shared; a Secondary cannot admit itself by starting."""

import socket
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from wingman_wire.errors import ApiError
from wingman_wire.models import Blocker, Page, Reference, WireModel


class SSHAddress(WireModel):
    user: str
    host: str
    port: int


class NodeView(WireModel):
    id: UUID
    ssh: SSHAddress
    role: Literal["main", "secondary"]
    https_base: str
    reachability: Literal["never_seen", "reachable", "stale", "offline"]
    observed_at: datetime | None
    instance_count: int
    membership_revision: int
    revision: int
    retired_at: datetime | None
    blockers: list[Blocker]
    coordinator: Reference | None = None


class NodePage(Page[NodeView]):
    membership_revision: int
    membership_etag: str


class NodeDirectory:
    def __init__(self, database, settings):
        self.database = database
        self.settings = settings

    @property
    def local_endpoint(self):
        host = self.settings.ssh_host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        scheme = (
            "http"
            if self.settings.allow_insecure_http and not self.settings.tls.certificate
            else "https"
        )
        return self.settings.https_base or (
            f"{scheme}://{host}:{self.settings.port}"
            f"{self.settings.path_prefix}{self.settings.api_prefix}"
        )

    async def initialize(self):
        settings = self.settings
        async with self.database.transaction() as connection:
            # Also serializes concurrent first Main startups and membership mutations.
            await connection.execute("SELECT pg_advisory_xact_lock(744931602)")
            if settings.node_role == "main":
                await connection.execute(
                    "INSERT INTO hangar.cluster (id) VALUES (%s) ON CONFLICT DO NOTHING",
                    (settings.cluster_id,),
                )
                main = await (
                    await connection.execute(
                        "SELECT id FROM hangar.node WHERE cluster_id=%s AND role_id=1 "
                        "AND deleted_at IS NULL",
                        (settings.cluster_id,),
                    )
                ).fetchone()
                if main and main["id"] != settings.node_id:
                    raise RuntimeError("Cluster already has a different Main node")
                await connection.execute(
                    "INSERT INTO hangar.node "
                    "(id,cluster_id,ssh_user,ssh_host,ssh_port,role_id,https_base,identity_host) "
                    "VALUES (%s,%s,%s,%s,%s,1,%s,%s) ON CONFLICT (id) DO NOTHING",
                    (
                        settings.node_id,
                        settings.cluster_id,
                        settings.ssh_user,
                        settings.ssh_host,
                        settings.ssh_port,
                        self.local_endpoint,
                        socket.gethostname(),
                    ),
                )
            local = await (
                await connection.execute(
                    "SELECT * FROM hangar.node WHERE id=%s", (settings.node_id,)
                )
            ).fetchone()
            if local and (
                local["cluster_id"] != settings.cluster_id
                or local["ssh_user"] != settings.ssh_user
                or local["identity_host"].lower() != socket.gethostname().lower()
                or local["role_id"] != (1 if settings.node_role == "main" else 2)
                or local["deleted_at"] is not None
            ):
                raise RuntimeError("Configured node identity conflicts with stored membership")

    async def membership_revision(self, connection):
        row = await (
            await connection.execute(
                "SELECT membership_revision FROM hangar.cluster WHERE id=%s",
                (self.settings.cluster_id,),
            )
        ).fetchone()
        return row["membership_revision"] if row else 0

    async def read(self, connection, node_id=None, *, now=None):
        rows = await (
            await connection.execute(
                "SELECT n.*,r.code AS role,c.membership_revision,o.observed_at,"
                "(SELECT count(*) FROM hangar.agent_instance i "
                "WHERE i.node_id=n.id AND i.ended_at IS NULL) AS instance_count,"
                "(SELECT jsonb_build_object('id',i.id,'label',i.label) "
                "FROM hangar.agent_instance i WHERE i.node_id=n.id "
                "AND i.base_group_id=2 AND i.ended_at IS NULL) AS coordinator,"
                "s.code AS reachability FROM hangar.node n "
                "JOIN hangar.cluster c ON c.id=n.cluster_id "
                "JOIN hangar.node_role r ON r.id=n.role_id "
                "LEFT JOIN LATERAL (SELECT * FROM hangar.node_observation "
                "WHERE node_id=n.id ORDER BY observed_at DESC,id DESC LIMIT 1) o ON true "
                "LEFT JOIN hangar.node_reachability s ON s.id=o.reachability_id "
                "WHERE n.cluster_id=%s AND "
                "((%s::uuid IS NULL AND n.deleted_at IS NULL) OR n.id=%s) "
                'ORDER BY r.id,n.ssh_host COLLATE "C",n.ssh_user,n.id',
                (self.settings.cluster_id, node_id, node_id),
            )
        ).fetchall()
        result = []
        now = now or datetime.now(UTC)
        for row in rows:
            state = row["reachability"] or "never_seen"
            if state == "reachable":
                age = (now - row["observed_at"]).total_seconds()
                if age > self.settings.heartbeat_interval * 4:
                    state = "offline"
                elif age > self.settings.heartbeat_interval * 2:
                    state = "stale"
            result.append(
                NodeView(
                    id=row["id"],
                    ssh={"user": row["ssh_user"], "host": row["ssh_host"], "port": row["ssh_port"]},
                    role=row["role"],
                    https_base=row["https_base"],
                    reachability=state,
                    observed_at=row["observed_at"],
                    instance_count=row["instance_count"],
                    coordinator=row["coordinator"],
                    membership_revision=row["membership_revision"],
                    revision=row["revision"],
                    retired_at=row["deleted_at"],
                    blockers=[Blocker(kind="main", id=str(row["id"]), label="Main node")]
                    if row["role"] == "main"
                    else [],
                ).model_dump(mode="json")
            )
        if node_id and not result:
            raise ApiError(404, "unknown_node", "Node does not belong to this cluster")
        return result[0] if node_id else result
