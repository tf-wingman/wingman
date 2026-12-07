"""Reconcile removal through Formation APIs without holding the membership lock over HTTP."""

from typing import Literal
from uuid import UUID

import httpx
from psycopg.types.json import Jsonb
from wingman_wire.client import ServiceClient
from wingman_wire.models import Blocker, ErrorBody, WireModel

from hangar.agent_registry.removal_blockers import local_blockers
from hangar.agent_registry.removal_reservation import MEMBERSHIP_LOCK


class FenceReply(WireModel):
    operation_id: UUID
    node_id: UUID
    membership_revision: int
    state: Literal["fenced", "released", "committed"]
    blockers: list[Blocker]


class RemovalProcess:
    def __init__(self, directory, *, transport=None):
        self.directory, self.database, self.settings = (
            directory,
            directory.database,
            directory.settings,
        )
        self.transport = transport

    async def read(self, operation_id):
        async with self.database.transaction() as connection:
            return await (
                await connection.execute(
                    "SELECT r.*,o.response_status,o.response_body FROM hangar.node_retirement r "
                    "JOIN hangar.node n ON n.id=r.node_id "
                    "JOIN hangar.operation_receipt o ON o.id=r.operation_receipt_id "
                    "WHERE r.id=%s AND n.cluster_id=%s",
                    (operation_id, self.settings.cluster_id),
                )
            ).fetchone()

    async def peer(self, row, method, suffix="", *, prepare=False):
        if not self.settings.formation_url:
            raise ValueError("Formation endpoint is not configured")
        path = f"runtime/nodes/{row['node_id']}/retirement-fences/{row['id']}{suffix}"
        async with ServiceClient(
            self.settings.formation_url,
            "formation",
            ca_file=self.settings.tls.ca_file,
            allow_insecure_http=self.settings.allow_insecure_http,
            transport=self.transport,
        ) as peer:
            response = await peer.http.request(
                method,
                path,
                json={
                    "membership_revision": row["membership_revision"],
                }
                if prepare
                else None,
            )
            response.raise_for_status()
            reply = FenceReply.model_validate(response.json())
            if (reply.operation_id, reply.node_id, reply.membership_revision) != (
                row["id"],
                row["node_id"],
                row["membership_revision"],
            ):
                raise ValueError("Formation returned another removal operation")
            return reply

    async def failure(self, connection, row, status, error):
        await connection.execute(
            "UPDATE hangar.node_retirement SET state_id=2,failure_status=%s,failure_body=%s,"
            "updated_at=clock_timestamp() WHERE id=%s AND state_id=1",
            (status, Jsonb(error.model_dump(mode="json")), row["id"]),
        )

    async def commit_local(self, operation_id, peer_blockers):
        async with self.database.transaction() as connection:
            await connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMBERSHIP_LOCK,))
            row = await (
                await connection.execute(
                    "SELECT * FROM hangar.node_retirement WHERE id=%s FOR UPDATE",
                    (operation_id,),
                )
            ).fetchone()
            if row["state_id"] != 1:
                return
            node = await (
                await connection.execute(
                    "SELECT * FROM hangar.node WHERE id=%s FOR UPDATE",
                    (row["node_id"],),
                )
            ).fetchone()
            coordinator = await (
                await connection.execute(
                    "SELECT id FROM hangar.agent_instance WHERE node_id=%s "
                    "AND base_group_id=2 AND ended_at IS NULL FOR UPDATE",
                    (row["node_id"],),
                )
            ).fetchone()
            revision = await self.directory.membership_revision(connection)
            if revision != row["membership_revision"]:
                await self.failure(
                    connection,
                    row,
                    412,
                    ErrorBody(
                        code="membership_changed",
                        message="Refresh membership before removing a node",
                        current_revision=revision,
                    ),
                )
                return
            blockers = [*peer_blockers, *await local_blockers(connection, row["node_id"])]
            if node["removal_operation_id"] != operation_id or not node["spawning_fenced"]:
                blockers.append(
                    Blocker(kind="fence", id=str(row["node_id"]), label="The removal fence changed")
                )
            if blockers:
                await self.failure(
                    connection,
                    row,
                    409,
                    ErrorBody(
                        code="node_removal_blocked",
                        message="Outstanding work prevents node removal",
                        blockers=blockers,
                    ),
                )
                return
            at = (await (await connection.execute("SELECT clock_timestamp() AS at")).fetchone())[
                "at"
            ]
            if coordinator:
                await connection.execute(
                    "UPDATE hangar.agent_instance SET status_id=6,ended_at=%s,"
                    "end_reason='node_retired',revision=revision+1,observed_at=%s,updated_at=%s "
                    "WHERE id=%s",
                    (at, at, at, coordinator["id"]),
                )
            await connection.execute(
                "UPDATE hangar.node SET deleted_at=%s,revision=revision+1,"
                "updated_at=%s WHERE id=%s",
                (at, at, row["node_id"]),
            )
            await connection.execute(
                "UPDATE hangar.cluster SET membership_revision=membership_revision+1,updated_at=%s "
                "WHERE id=%s",
                (at, self.settings.cluster_id),
            )
            await connection.execute(
                "UPDATE hangar.node_retirement SET state_id=4,committed_at=%s,"
                "committed_revision=%s,retired_coordinator_id=%s,updated_at=%s WHERE id=%s",
                (at, revision + 1, coordinator["id"] if coordinator else None, at, operation_id),
            )

    async def finish(self, operation_id, *, committed):
        async with self.database.transaction() as connection:
            await connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMBERSHIP_LOCK,))
            row = await (
                await connection.execute(
                    "SELECT * FROM hangar.node_retirement WHERE id=%s FOR UPDATE",
                    (operation_id,),
                )
            ).fetchone()
            if row["state_id"] != (4 if committed else 2):
                return
            if committed:
                status, body = (
                    200,
                    {
                        "node_id": str(row["node_id"]),
                        "retired_at": row["committed_at"].isoformat(),
                        "retired_coordinator_id": str(row["retired_coordinator_id"])
                        if row["retired_coordinator_id"]
                        else None,
                        "membership_revision": row["committed_revision"],
                    },
                )
            else:
                status, body = row["failure_status"], row["failure_body"]
                await connection.execute(
                    "UPDATE hangar.node SET spawning_fenced=false,removal_operation_id=NULL,"
                    "updated_at=clock_timestamp() WHERE id=%s AND removal_operation_id=%s "
                    "AND deleted_at IS NULL",
                    (row["node_id"], operation_id),
                )
            await connection.execute(
                "UPDATE hangar.node_retirement SET state_id=%s,last_error=NULL,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (5 if committed else 3, operation_id),
            )
            await connection.execute(
                "UPDATE hangar.operation_receipt SET response_status=%s,response_body=%s,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (status, Jsonb(body), row["operation_receipt_id"]),
            )

    async def advance(self, operation_id):
        try:
            for _ in range(3):
                row = await self.read(operation_id)
                if row["state_id"] == 1:
                    reply = await self.peer(row, "PUT", prepare=True)
                    if reply.state != "fenced":
                        raise ValueError("Formation's removal fence is not active")
                    await self.commit_local(operation_id, reply.blockers)
                elif row["state_id"] in (2, 4):
                    committed = row["state_id"] == 4
                    reply = await self.peer(
                        row, "POST" if committed else "DELETE", "/commit" if committed else ""
                    )
                    if reply.state != ("committed" if committed else "released"):
                        raise ValueError("Formation did not confirm removal completion")
                    await self.finish(operation_id, committed=committed)
                else:
                    break
        except httpx.HTTPError, ValueError:
            async with self.database.transaction() as connection:
                await connection.execute(
                    "UPDATE hangar.node_retirement SET last_error='formation_reply_unconfirmed',"
                    "updated_at=clock_timestamp() WHERE id=%s AND state_id IN (1,2,4)",
                    (operation_id,),
                )
        result = await self.read(operation_id)
        return result["response_status"], result["response_body"]
