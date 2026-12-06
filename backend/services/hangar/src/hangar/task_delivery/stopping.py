"""Fence a specific execution before interrupting it; notification alone is not proof of stop."""

import asyncio
import hashlib
from pathlib import Path

from psycopg.types.json import Jsonb
from wingman_wire.database import fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Stopped


class StopController:
    def __init__(self, database, settings, harness):
        self.database, self.settings, self.harness = database, settings, harness
        self.jobs = {}
        self.capacity = asyncio.Semaphore(8)
        self.changed = asyncio.Event()

    async def target(self, connection, frame):
        row = await (
            await connection.execute(
                "SELECT t.*,e.task_id,a.node_id,b.provider_thread_ref,b.connector_id,a.workspace "
                "FROM hangar.thread_turn t JOIN hangar.agent_instance a ON a.id=t.instance_id "
                "JOIN hangar.conversation_entry e ON e.id=t.input_entry_id "
                "LEFT JOIN hangar.thread_binding b ON b.instance_id=t.instance_id "
                "WHERE t.request_id=%s FOR UPDATE OF t",
                (frame.target_start_dispatch_id,),
            )
        ).fetchone()
        if row and (
            row["task_id"] != frame.task_id
            or row["instance_id"] != frame.agent_id
            or row["node_id"] != self.settings.node_id
        ):
            raise ApiError(
                409, "stop_target_mismatch", "The execution belongs to another Task or Drone"
            )
        return row

    async def accept(self, frame):
        body, digest = frame.model_dump(mode="json"), fingerprint(frame.model_dump(mode="json"))
        lock = int.from_bytes(
            hashlib.sha256(f"stop:{frame.stop_id}".encode()).digest()[:8], signed=True
        )
        async with self.database.transaction() as connection:
            await connection.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
            existing = await (
                await connection.execute(
                    "SELECT * FROM hangar.task_stop_fence WHERE id=%s",
                    (frame.stop_id,),
                )
            ).fetchone()
            if existing:
                if (
                    existing["request_fingerprint"] != digest
                    or existing["node_id"] != self.settings.node_id
                ):
                    raise ApiError(409, "stop_conflict", "Stop ID was used for another execution")
                return self.report(existing)
            authoritative = await (
                await connection.execute(
                    "SELECT body FROM formation.worker_stop "
                    "WHERE id=%s AND node_id=%s AND agent_id=%s",
                    (frame.stop_id, self.settings.node_id, frame.agent_id),
                )
            ).fetchone()
            if not authoritative or authoritative["body"] != body:
                raise ApiError(
                    409, "stop_content_mismatch", "Stop differs from Formation's request"
                )
            turn = await self.target(connection, frame)
            row = await (
                await connection.execute(
                    "INSERT INTO hangar.task_stop_fence "
                    "(id,task_id,instance_id,node_id,target_start_dispatch_id,"
                    "request_fingerprint,body) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                    (
                        frame.stop_id,
                        frame.task_id,
                        frame.agent_id,
                        self.settings.node_id,
                        frame.target_start_dispatch_id,
                        digest,
                        Jsonb(body),
                    ),
                )
            ).fetchone()
            if turn and turn["state_id"] == 1 and turn["attempted_at"] is None:
                await connection.execute(
                    "UPDATE hangar.thread_turn SET state_id=5,error_code='stopped_before_start',"
                    "completed_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=%s",
                    (turn["id"],),
                )
                turn["state_id"] = 5
            if not turn or turn["state_id"] in (3, 5):
                row = await self.confirm(connection, row)
        self.changed.set()
        return self.report(row)

    async def confirm(self, connection, row):
        confirmed = await (
            await connection.execute(
                "UPDATE hangar.task_stop_fence SET state_id=2,stopped_at=clock_timestamp(),"
                "updated_at=clock_timestamp() WHERE id=%s RETURNING *",
                (row["id"],),
            )
        ).fetchone()
        await connection.execute(
            "UPDATE hangar.task_delivery d SET state_id="
            "CASE WHEN t.started_at IS NULL THEN 5 ELSE 2 END,"
            "attempted_at=COALESCE(d.attempted_at,t.attempted_at),"
            "confirmed_at=COALESCE(d.confirmed_at,t.started_at),reason='execution_stopped',"
            "resolved_at=COALESCE(d.resolved_at,clock_timestamp()),updated_at=clock_timestamp() "
            "FROM hangar.thread_turn t WHERE t.request_id=d.dispatch_id AND d.dispatch_id=%s",
            (row["target_start_dispatch_id"],),
        )
        await connection.execute(
            "UPDATE hangar.task_outcome SET state_id=3,error_code='execution_stopped',"
            "updated_at=clock_timestamp() WHERE dispatch_id=%s AND state_id=1 "
            "AND body->>'kind'<>'provider_safety_stop'",
            (row["target_start_dispatch_id"],),
        )
        await connection.execute(
            "UPDATE hangar.task_delivery SET state_id=5,reason='execution_stopped',"
            "resolved_at=COALESCE(resolved_at,clock_timestamp()),updated_at=clock_timestamp() "
            "WHERE node_id=%s AND operation='update' AND state_id IN (1,4) "
            "AND body->>'target_start_dispatch_id'=%s",
            (self.settings.node_id, str(row["target_start_dispatch_id"])),
        )
        await connection.execute(
            "UPDATE hangar.agent_instance SET status_id=2,revision=revision+1,"
            "observed_at=clock_timestamp(),updated_at=clock_timestamp() "
            "WHERE id=%s AND ended_at IS NULL AND status_id<>2 AND NOT EXISTS "
            "(SELECT 1 FROM hangar.thread_turn WHERE instance_id=%s "
            "AND request_id<>%s AND state_id IN (1,2,4))",
            (row["instance_id"], row["instance_id"], row["target_start_dispatch_id"]),
        )
        return confirmed

    def report(self, row):
        return Stopped(
            type="stopped",
            stop_id=row["id"],
            agent_id=row["instance_id"],
            target_start_dispatch_id=row["target_start_dispatch_id"],
            state="confirmed" if row["state_id"] == 2 else "uncertain",
            observed_at=row["stopped_at"] or row["updated_at"],
        )

    async def process(self, stop_id):
        from wingman_wire.protocol import Stop

        async with self.capacity:
            async with self.database.transaction() as connection:
                row = await (
                    await connection.execute(
                        "SELECT * FROM hangar.task_stop_fence WHERE id=%s AND node_id=%s",
                        (stop_id, self.settings.node_id),
                    )
                ).fetchone()
                if row["state_id"] == 2:
                    return self.report(row)
                frame = Stop.model_validate(row["body"])
                turn = await self.target(connection, frame)
            job = self.harness.jobs.get(frame.target_start_dispatch_id)
            if turn and turn["state_id"] not in (3, 5) and job is not None:
                try:
                    provider, session = await self.harness.runtime.bind(
                        turn["provider_thread_ref"],
                        Path(turn["workspace"]),
                        connector_id=turn["connector_id"],
                    )
                    await provider.interrupt(session, str(frame.target_start_dispatch_id))
                except Exception:
                    pass  # The native result below, rather than a notification, supplies proof.
                await asyncio.wait({job}, timeout=5)
            async with self.database.transaction() as connection:
                latest = await (
                    await connection.execute(
                        "SELECT * FROM hangar.task_stop_fence WHERE id=%s FOR UPDATE",
                        (stop_id,),
                    )
                ).fetchone()
                if latest["state_id"] == 2:
                    return self.report(latest)
                turn = await self.target(connection, frame)
                if not turn or turn["state_id"] in (3, 5):
                    latest = await self.confirm(connection, latest)
                else:
                    latest = await (
                        await connection.execute(
                            "UPDATE hangar.task_stop_fence SET state_id=3,"
                            "updated_at=clock_timestamp() "
                            "WHERE id=%s RETURNING *",
                            (stop_id,),
                        )
                    ).fetchone()
            self.changed.set()
            return self.report(latest)

    def start(self, stop_id):
        task = self.jobs.get(stop_id)
        if task is None:
            task = asyncio.create_task(self.process(stop_id))
            self.jobs[stop_id] = task
            task.add_done_callback(lambda completed: self._forget(stop_id, completed))
        return task

    def _forget(self, stop_id, task):
        self.jobs.pop(stop_id, None)
        if not task.cancelled():
            task.exception()

    async def reports(self):
        async with self.database.transaction() as connection:
            rows = await (
                await connection.execute(
                    "SELECT s.*,s.updated_at<clock_timestamp()-interval '2 seconds' AS retry "
                    "FROM hangar.task_stop_fence s JOIN formation.worker_stop f ON f.id=s.id "
                    "WHERE s.node_id=%s AND f.state_id<>2 ORDER BY s.updated_at,s.id",
                    (self.settings.node_id,),
                )
            ).fetchall()
        for row in rows:
            if row["state_id"] == 1 or (row["state_id"] == 3 and row["retry"]):
                self.start(row["id"])
        return [self.report(row) for row in rows]

    async def close(self):
        tasks = list(self.jobs.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
