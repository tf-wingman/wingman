"""Replay each immutable native-loss event through Formation's API until acknowledged."""

import asyncio
from uuid import UUID

import httpx
from psycopg.types.json import Jsonb
from wingman_wire.client import ServiceClient, ServiceMismatch
from wingman_wire.models import WireModel
from wingman_wire.protocol import Role


class Acknowledgement(WireModel):
    agent_id: UUID
    task_id: UUID | None
    affected_roles: list[Role]
    status: str | None
    entry_id: UUID | None


class ThreadLossReporter:
    def __init__(self, database, settings, *, transport=None):
        self.database, self.settings, self.transport = database, settings, transport
        self.capacity = asyncio.Semaphore(8)
        self.last_error = None

    async def submit(self, peer, row):
        body = {
            "node_id": str(row["node_id"]),
            "agent_id": str(row["agent_id"]),
            "thread_ref": row["provider_thread_ref"],
            "observed_at": row["observed_at"].isoformat(),
            "reason": row["reason"],
        }
        async with self.capacity:
            try:
                response = await peer.http.post(
                    "runtime/thread-losses",
                    json=body,
                    headers={"Idempotency-Key": str(row["id"])},
                )
                response.raise_for_status()
                accepted = Acknowledgement.model_validate(response.json())
                if accepted.agent_id != row["agent_id"] or accepted.task_id != row["task_id"]:
                    raise ValueError("Formation acknowledged another instance or Task")
            except httpx.HTTPError, ValueError:
                self.last_error = "thread_loss_unconfirmed"
                return False
            async with self.database.transaction() as connection:
                current = await (
                    await connection.execute(
                        "SELECT reported_at,response_body FROM hangar.thread_loss "
                        "WHERE id=%s FOR UPDATE",
                        (row["id"],),
                    )
                ).fetchone()
                result = accepted.model_dump(mode="json")
                if current["reported_at"] is None:
                    await connection.execute(
                        "UPDATE hangar.thread_loss SET reported_at=clock_timestamp(),"
                        "response_body=%s,updated_at=clock_timestamp() WHERE id=%s",
                        (Jsonb(result), row["id"]),
                    )
                elif current["response_body"] != result:
                    self.last_error = "thread_loss_reply_conflict"
                    return False
            return True

    async def drain(self):
        if not self.settings.formation_url:
            return 0
        async with self.database.transaction() as connection:
            rows = await (
                await connection.execute(
                    "SELECT l.*,a.id AS agent_id,a.node_id,b.provider_thread_ref,"
                    "(SELECT w.task_id FROM formation.worker_assignment w "
                    "WHERE w.agent_id=a.id LIMIT 1) AS task_id "
                    "FROM hangar.thread_loss l "
                    "JOIN hangar.thread_binding b ON b.id=l.thread_binding_id "
                    "JOIN hangar.agent_instance a ON a.id=b.instance_id "
                    "WHERE a.node_id=%s AND a.base_group_id<>5 AND l.reported_at IS NULL "
                    "ORDER BY l.created_at,l.id LIMIT 32",
                    (self.settings.node_id,),
                )
            ).fetchall()
        if not rows:
            return 0
        self.last_error = None
        try:
            async with ServiceClient(
                self.settings.formation_url,
                "formation",
                ca_file=self.settings.tls.ca_file,
                allow_insecure_http=self.settings.allow_insecure_http,
                transport=self.transport,
            ) as peer:
                accepted = await asyncio.gather(*(self.submit(peer, row) for row in rows))
            return sum(accepted)
        except httpx.HTTPError, ServiceMismatch, ValueError:
            self.last_error = "formation_unavailable"
            return 0

    async def run(self):
        if not self.settings.formation_url:
            await asyncio.Event().wait()
        while True:
            await self.drain()
            await asyncio.sleep(2)
