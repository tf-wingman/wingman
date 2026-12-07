"""Submit stored outcomes through Formation HTTPS; acceptance links only Hangar-owned records."""

import asyncio
from uuid import UUID

import httpx
from psycopg.types.json import Jsonb
from pydantic import Field
from wingman_wire.client import ServiceClient, ServiceMismatch
from wingman_wire.errors import ApiError
from wingman_wire.models import WireModel

from hangar.conversation.record import link_task_result


class AcceptedEntry(WireModel):
    task_id: UUID
    entry_id: UUID
    sequence: int = Field(ge=1)
    status: str


class TaskOutbox:
    def __init__(self, database, settings, *, transport=None):
        self.database = database
        self.settings = settings
        self.transport = transport
        self.capacity = asyncio.Semaphore(8)

    async def condition(self, outcome_id, code, *, held=False, status=None):
        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.task_outcome SET state_id=%s,error_code=%s,response_status=%s,"
                "updated_at=clock_timestamp() WHERE id=%s AND state_id=1",
                (3 if held else 1, code, status, outcome_id),
            )

    async def pending(self):
        async with self.database.transaction() as connection:
            return await (
                await connection.execute(
                    "SELECT o.*,d.instance_id,d.node_id FROM hangar.task_outcome o "
                    "JOIN hangar.task_delivery d ON d.dispatch_id=o.dispatch_id "
                    "WHERE d.node_id=%s AND o.state_id=1 "
                    "AND (d.state_id=2 OR o.body->>'kind' IN "
                    "('provider_safety_stop','execution_error')) "
                    "AND (o.last_attempt_at IS NULL OR "
                    "o.last_attempt_at<clock_timestamp()-interval '2 seconds') "
                    "ORDER BY o.created_at,o.id LIMIT 100",
                    (self.settings.node_id,),
                )
            ).fetchall()

    async def submit(self, peer, row):
        async with self.capacity:
            async with self.database.transaction() as connection:
                claimed = await (
                    await connection.execute(
                        "UPDATE hangar.task_outcome SET "
                        "attempted_at=COALESCE(attempted_at,clock_timestamp()),"
                        "last_attempt_at=clock_timestamp(),updated_at=clock_timestamp() "
                        "WHERE id=%s AND state_id=1 RETURNING id",
                        (row["id"],),
                    )
                ).fetchone()
            if not claimed:
                return None
            try:
                response = await peer.http.post(
                    f"tasks/{row['task_id']}/entries",
                    json=row["body"],
                    headers={"Idempotency-Key": row["operation_key"]},
                )
                if response.status_code == 409:
                    rejection = response.json()
                    if isinstance(rejection, dict) and rejection.get("code") == "updates_pending":
                        await self.condition(row["id"], "waiting_for_updates", status=409)
                        return None
                    async with self.database.transaction() as connection:
                        assignment = await (
                            await connection.execute(
                                "SELECT active_dispatch_id,status_id "
                                "FROM formation.worker_assignment "
                                "WHERE agent_id=%s AND task_id=%s LIMIT 1",
                                (row["instance_id"], row["task_id"]),
                            )
                        ).fetchone()
                    if (
                        assignment
                        and assignment["active_dispatch_id"] == row["dispatch_id"]
                        and assignment["status_id"] in (1, 2, 3, 4, 5, 6, 7, 8)
                        and isinstance(rejection, dict)
                        and rejection.get("code") == "execution_mismatch"
                    ):
                        await self.condition(row["id"], "waiting_for_start", status=409)
                        return row["dispatch_id"]
                    await self.condition(row["id"], "outcome_superseded", held=True, status=409)
                    async with self.database.transaction() as connection:
                        await connection.execute(
                            "UPDATE hangar.task_delivery d SET "
                            "resolved_at=COALESCE(d.resolved_at,clock_timestamp()),"
                            "updated_at=clock_timestamp() FROM hangar.thread_turn t "
                            "WHERE d.dispatch_id=%s AND t.request_id=d.dispatch_id "
                            "AND t.state_id IN (3,5)",
                            (row["dispatch_id"],),
                        )
                    return None
                if response.status_code >= 500:
                    await self.condition(
                        row["id"], "formation_unavailable", status=response.status_code
                    )
                    return None
                if response.status_code >= 400:
                    await self.condition(
                        row["id"], "formation_rejected", held=True, status=response.status_code
                    )
                    return None
                accepted = AcceptedEntry.model_validate(response.json())
                if accepted.task_id != row["task_id"]:
                    raise ValueError("Formation returned another Task")
                if (
                    row["body"]["kind"] in ("done", "failed")
                    and accepted.status != row["body"]["kind"]
                ):
                    raise ValueError("Formation returned another outcome")
                if row["body"]["kind"] == "provider_safety_stop" and accepted.status != "blocked":
                    raise ValueError("Formation did not confirm the provider safety block")
            except httpx.HTTPError, ValueError:
                await self.condition(row["id"], "formation_reply_unconfirmed")
                return None
            async with self.database.transaction() as connection:
                current = await (
                    await connection.execute(
                        "SELECT * FROM hangar.task_outcome WHERE id=%s FOR UPDATE", (row["id"],)
                    )
                ).fetchone()
                if current["state_id"] == 2:
                    if current["formation_entry_id"] != accepted.entry_id:
                        raise ApiError(
                            503,
                            "formation_reply_conflict",
                            "Formation returned conflicting accepted entries",
                        )
                    return None
                await link_task_result(
                    connection, row["conversation_entry_id"], row["task_id"], accepted.entry_id
                )
                await connection.execute(
                    "UPDATE hangar.task_outcome SET state_id=2,accepted_at=clock_timestamp(),"
                    "formation_entry_id=%s,response_status=%s,response_body=%s,error_code=NULL,"
                    "updated_at=clock_timestamp() WHERE id=%s",
                    (
                        accepted.entry_id,
                        response.status_code,
                        Jsonb(accepted.model_dump(mode="json")),
                        row["id"],
                    ),
                )
                if row["body"]["kind"] != "execution_error":
                    await connection.execute(
                        "UPDATE hangar.task_delivery SET "
                        "resolved_at=clock_timestamp(),updated_at=clock_timestamp() "
                        "WHERE dispatch_id=%s AND resolved_at IS NULL",
                        (row["dispatch_id"],),
                    )
            return None

    async def drain(self):
        rows = await self.pending()
        if not rows or not self.settings.formation_url:
            return set()
        try:
            async with ServiceClient(
                self.settings.formation_url,
                "formation",
                ca_file=self.settings.tls.ca_file,
                allow_insecure_http=self.settings.allow_insecure_http,
                transport=self.transport,
            ) as peer:
                results = await asyncio.gather(*(self.submit(peer, row) for row in rows))
                return {value for value in results if value is not None}
        except httpx.HTTPError, ServiceMismatch, ValueError:
            for row in rows:
                await self.condition(row["id"], "formation_unavailable")
            return set()
