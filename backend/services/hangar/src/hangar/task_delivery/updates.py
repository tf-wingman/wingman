"""Accept steering input once and apply it only to its saved coding-tool execution."""

import asyncio
import hashlib
from pathlib import Path

from psycopg.types.json import Jsonb
from wingman_wire.database import canonical, fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment

from hangar.agent_harness.turn import bound_instance, prepare
from hangar.agent_registry.lifecycle import record_thread_loss
from hangar.coding_agent_connector.types import SteeringUnsupported, ThreadMissing, TurnNotActive
from hangar.conversation.record import EntryDraft, append
from hangar.task_delivery.admission import existing_delivery
from hangar.task_delivery.files import AttachmentCache
from hangar.task_delivery.prompt import attachment_refs
from hangar.task_delivery.state import STATE


class UpdateController:
    def __init__(self, database, settings, harness, *, files=None):
        self.database, self.settings, self.harness = database, settings, harness
        self.files = files or AttachmentCache(settings)
        self.jobs, self.capacity = {}, asyncio.Semaphore(8)
        self.changed = asyncio.Event()

    async def authoritative(self, connection, frame):
        row = await (
            await connection.execute(
                "SELECT * FROM formation.worker_dispatch "
                "WHERE id=%s AND node_id=%s AND agent_id=%s",
                (frame.dispatch_id, self.settings.node_id, frame.agent_id),
            )
        ).fetchone()
        if not row or row["body"] != frame.model_dump(mode="json"):
            raise ApiError(
                409, "dispatch_content_mismatch", "Update differs from Formation's request"
            )
        parent = await (
            await connection.execute(
                "SELECT agent_id,body FROM formation.worker_dispatch "
                "WHERE id=%s AND task_id=%s AND node_id=%s",
                (frame.target_start_dispatch_id, frame.task_id, self.settings.node_id),
            )
        ).fetchone()
        if (
            not parent
            or parent["agent_id"] != frame.agent_id
            or parent["body"]["role"] != frame.role
        ):
            raise ApiError(409, "task_binding_mismatch", "Update targets another worker or role")
        return row

    async def accept(self, frame):
        if frame.operation != "update":
            raise ApiError(422, "dispatch_operation", "Steering requires an update dispatch")
        digest = fingerprint(frame.model_dump(mode="json"))
        async with self.database.transaction() as connection:
            known = await existing_delivery(connection, self.settings, frame, digest)
            if known:
                return known
            await self.authoritative(connection, frame)
        attachments = attachment_refs(frame)
        manifest = await self.files.materialize(attachments)
        lock = int.from_bytes(
            hashlib.sha256(f"dispatch:{frame.dispatch_id}".encode()).digest()[:8], signed=True
        )
        async with self.database.transaction() as connection:
            await connection.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
            known = await existing_delivery(connection, self.settings, frame, digest)
            if known:
                return known
            authoritative = await self.authoritative(connection, frame)
            instance = await bound_instance(connection, self.settings, frame.agent_id)
            if not instance or instance["base_group_id"] != 4:
                raise ApiError(409, "task_binding_mismatch", "Updates target a locally bound Drone")
            stopped = await (
                await connection.execute(
                    "SELECT id FROM hangar.task_stop_fence WHERE target_start_dispatch_id=%s",
                    (frame.target_start_dispatch_id,),
                )
            ).fetchone()
            reason = None
            if stopped:
                reason = "execution_stopped"
            elif (
                authoritative["state_id"] == 7
                or authoritative["active_dispatch_id"] != frame.target_start_dispatch_id
                or authoritative["task_status_id"]
                != {"assignee": 2, "tester": 4, "fixer": 6}[frame.role]
            ):
                reason = "dispatch_superseded"
            elif instance["ended_at"] is not None:
                reason = "thread_lost"
            entry_id = None
            if reason is None:
                text = (
                    f"Task ID: {frame.task_id}\nActing role: {frame.role}\n"
                    f"Current start dispatch: {frame.target_start_dispatch_id}\n"
                    "Incorporate this Task input into your current turn "
                    "before deciding its outcome.\n"
                    + canonical(
                        {
                            "payload": frame.payload.model_dump(mode="json"),
                            "history": [entry.model_dump(mode="json") for entry in frame.history],
                            "local_attachments": manifest,
                        }
                    )
                )
                entry = await append(
                    connection,
                    instance["conversation_id"],
                    EntryDraft(
                        kind="input",
                        actor={"kind": "system"},
                        text=prepare(instance, text, source_label="Formation Task update"),
                        attachments=attachments,
                        task_id=frame.task_id,
                        dispatch_id=frame.dispatch_id,
                        source_task_entry_id=frame.source_entry_id,
                    ),
                )
                entry_id = entry["id"]
            saved = await (
                await connection.execute(
                    "INSERT INTO hangar.task_delivery "
                    "(dispatch_id,instance_id,node_id,task_id,source_entry_id,source_sequence,operation,"
                    "request_fingerprint,body,input_entry_id,state_id,reason) "
                    "VALUES (%s,%s,%s,%s,%s,%s,'update',%s,%s,%s,%s,%s) RETURNING *",
                    (
                        frame.dispatch_id,
                        frame.agent_id,
                        self.settings.node_id,
                        frame.task_id,
                        frame.source_entry_id,
                        frame.source_sequence,
                        digest,
                        Jsonb(frame.model_dump(mode="json")),
                        entry_id,
                        5 if reason else 1,
                        reason,
                    ),
                )
            ).fetchone()
        self.changed.set()
        return saved

    async def current(self, dispatch_id):
        async with self.database.transaction() as connection:
            return await (
                await connection.execute(
                    "SELECT d.*,e.text AS prompt,t.state_id AS parent_state,"
                    "t.request_id AS parent_id,a.workspace,a.ended_at,b.provider_thread_ref,"
                    "b.connector_id "
                    "FROM hangar.task_delivery d "
                    "JOIN hangar.agent_instance a ON a.id=d.instance_id "
                    "JOIN hangar.thread_binding b ON b.instance_id=a.id "
                    "LEFT JOIN hangar.conversation_entry e ON e.id=d.input_entry_id "
                    "LEFT JOIN hangar.thread_turn t "
                    "ON t.request_id=(d.body->>'target_start_dispatch_id')::uuid "
                    "WHERE d.dispatch_id=%s AND d.node_id=%s AND d.operation='update'",
                    (dispatch_id, self.settings.node_id),
                )
            ).fetchone()

    async def finish(self, row, state, reason=None, reference=None, *, close_parent=False):
        async with self.database.transaction() as connection:
            current = await (
                await connection.execute(
                    "SELECT * FROM hangar.task_delivery WHERE id=%s FOR UPDATE",
                    (row["id"],),
                )
            ).fetchone()
            if current["state_id"] in (3, 5):
                return current
            if close_parent:
                await connection.execute(
                    "UPDATE hangar.thread_turn SET state_id=5,completed_at=clock_timestamp(),"
                    "updated_at=clock_timestamp() WHERE request_id=%s AND state_id=4",
                    (row["parent_id"],),
                )
                await connection.execute(
                    "UPDATE hangar.agent_instance SET status_id=2,revision=revision+1,"
                    "observed_at=clock_timestamp(),updated_at=clock_timestamp() "
                    "WHERE id=%s AND ended_at IS NULL AND status_id=5 AND NOT EXISTS "
                    "(SELECT 1 FROM hangar.thread_turn "
                    "WHERE instance_id=%s AND state_id IN (1,2,4))",
                    (row["instance_id"], row["instance_id"]),
                )
            result = await (
                await connection.execute(
                    "UPDATE hangar.task_delivery SET state_id=%s,reason=%s,provider_turn_ref=%s,"
                    "confirmed_at=CASE WHEN %s=3 THEN clock_timestamp() ELSE confirmed_at END,"
                    "updated_at=clock_timestamp() WHERE id=%s RETURNING *",
                    (state, reason, reference, state, row["id"]),
                )
            ).fetchone()
        self.changed.set()
        return result

    async def process(self, dispatch_id):
        async with self.capacity:
            row = await self.current(dispatch_id)
            if row["state_id"] in (3, 5):
                return row
            if row["ended_at"] is not None:
                return await self.finish(row, 5, "thread_lost")
            if row["parent_state"] in (3, 5) and (
                row["attempted_at"] is None or row["reason"] == "target_state_pending"
            ):
                return await self.finish(row, 5, "target_finished")
            if row["attempted_at"] is not None:
                if row["state_id"] == 1:
                    return await self.finish(row, 4, "steering_unconfirmed")
                return row
            if row["parent_state"] != 2:
                return await self.finish(row, 4, "target_state_pending")
            async with self.database.transaction() as connection:
                attachments = await (
                    await connection.execute(
                        "SELECT hash,filename FROM hangar.file_in_conversation_entry "
                        "WHERE conversation_entry_id=%s ORDER BY position",
                        (row["input_entry_id"],),
                    )
                ).fetchall()
            try:
                await self.files.materialize([Attachment(**item) for item in attachments])
            except ApiError:
                return row
            async with self.database.transaction() as connection:
                claimed = await (
                    await connection.execute(
                        "UPDATE hangar.task_delivery SET attempted_at=clock_timestamp(),"
                        "updated_at=clock_timestamp() WHERE id=%s AND state_id=1 "
                        "AND attempted_at IS NULL AND NOT EXISTS "
                        "(SELECT 1 FROM hangar.task_stop_fence "
                        "WHERE target_start_dispatch_id=%s) RETURNING id",
                        (row["id"], row["parent_id"]),
                    )
                ).fetchone()
            if not claimed:
                return await self.current(dispatch_id)
            try:
                provider, session = await self.harness.runtime.bind(
                    row["provider_thread_ref"],
                    Path(row["workspace"]),
                    connector_id=row["connector_id"],
                )
                result = await provider.steer(
                    session, [{"type": "text", "text": row["prompt"]}], str(row["parent_id"])
                )
                if result.state == "delivered":
                    return await self.finish(row, 3, reference=result.message_id)
                if result.state == "target_finished":
                    return await self.finish(row, 5, "target_finished", close_parent=True)
                return await self.finish(row, 4, "steering_reply_unconfirmed")
            except TurnNotActive:
                latest = await self.current(dispatch_id)
                return await self.finish(
                    row,
                    5 if latest["parent_state"] in (3, 5) else 4,
                    "target_finished"
                    if latest["parent_state"] in (3, 5)
                    else "target_state_pending",
                )
            except SteeringUnsupported:
                return await self.finish(row, 5, "steering_unsupported")
            except ThreadMissing:
                async with self.database.transaction() as connection:
                    await record_thread_loss(connection, row["instance_id"], self.settings.node_id)
                return await self.finish(row, 5, "thread_lost")
            except asyncio.CancelledError:
                await self.finish(row, 4, "steering_interrupted")
                raise
            except Exception:
                return await self.finish(row, 4, "steering_unconfirmed")

    def start(self, dispatch_id):
        task = self.jobs.get(dispatch_id)
        if task is None:
            task = asyncio.create_task(self.process(dispatch_id))
            self.jobs[dispatch_id] = task
            task.add_done_callback(lambda completed: self._forget(dispatch_id, completed))
        return task

    def _forget(self, dispatch_id, task):
        self.jobs.pop(dispatch_id, None)
        if not task.cancelled():
            task.exception()

    async def reports(self):
        from wingman_wire.protocol import Delivery

        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.task_delivery d SET resolved_at=clock_timestamp(),"
                "updated_at=clock_timestamp() FROM formation.worker_dispatch f "
                "WHERE d.dispatch_id=f.id AND d.node_id=%s AND d.operation='update' "
                "AND d.resolved_at IS NULL AND f.state_id IN (4,6,7) AND d.state_id IN (3,5)",
                (self.settings.node_id,),
            )
            rows = await (
                await connection.execute(
                    "SELECT d.*,t.state_id AS parent_state FROM hangar.task_delivery d "
                    "LEFT JOIN hangar.thread_turn t "
                    "ON t.request_id=(d.body->>'target_start_dispatch_id')::uuid "
                    "WHERE d.node_id=%s AND d.operation='update' AND d.resolved_at IS NULL "
                    "ORDER BY d.source_sequence,d.id",
                    (self.settings.node_id,),
                )
            ).fetchall()
        for row in rows:
            if row["state_id"] == 1 or (
                row["state_id"] == 4
                and row["reason"] == "target_state_pending"
                and row["parent_state"] in (3, 5)
            ):
                self.start(row["dispatch_id"])
        return [
            Delivery(
                type="delivery",
                dispatch_id=row["dispatch_id"],
                agent_id=row["instance_id"],
                state=STATE[row["state_id"]],
                observed_at=row["confirmed_at"] or row["updated_at"],
                conversation_entry_id=row["input_entry_id"],
                provider_turn_ref=row["provider_turn_ref"],
                reason=row["reason"],
            )
            for row in rows
        ]

    async def close(self):
        tasks = list(self.jobs.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
