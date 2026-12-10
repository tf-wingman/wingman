"""Native turns run outside database transactions; saved attempts are never blindly resent."""

import asyncio
from pathlib import Path

from psycopg.errors import ForeignKeyViolation
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment

from hangar.agent_harness.decisions import Decisions
from hangar.agent_harness.turn import accept_commander_text, read
from hangar.agent_registry.creation import InstanceCreation
from hangar.agent_registry.lifecycle import record_thread_loss
from hangar.chat_adapter.outgoing import enqueue as enqueue_chat
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.coding_agent_connector.types import ThreadMissing
from hangar.coding_agent_connector.work import WorkCapture
from hangar.conversation.record import EntryDraft, append
from hangar.task_delivery.files import AttachmentCache
from hangar.task_delivery.queue import TurnDecision, queue


class AgentHarness:
    def __init__(self, database, settings, runtime, *, files=None):
        self.database = database
        self.settings = settings
        self.runtime = runtime
        self.commands = InstanceCreation(database, settings, runtime)
        self.jobs = {}
        self.changed = asyncio.Event()
        self.files = files or AttachmentCache(settings)
        self.live_text = {}
        self.live_work = {}
        self.live_targets = {}
        self.decisions = Decisions(database, settings)
        if self.runtime is not None:
            self.runtime.on_text = self._text
            self.runtime.on_work = self._work
            self.runtime.on_request = self.decisions.ask

    def _text(self, request_id, text):
        if request_id in self.live_text:
            self.live_text[request_id] = (self.live_text[request_id] + text)[-32_768:]

    def _work(self, request_id, item_id, parse, payload, workspace):
        capture = self.live_work.get(request_id)
        if capture:
            capture.observe(item_id, parse, payload, workspace)

    def _saved_work(self, turn):
        capture = self.live_work.get(str(turn["request_id"]))
        report = capture.report(settled=True) if capture else None
        if report:
            return Jsonb(
                {
                    "report": report.model_dump(mode="json"),
                    "summary": report.summary().model_dump(mode="json"),
                }
            )
        return None

    async def commander_text(self, request, *, timeout=None):
        await accept_commander_text(
            self.database,
            self.settings,
            request,
            attachment_directory=getattr(self.files, "directory", None),
        )
        return await self.process(request.request_id, timeout=timeout)

    async def process(self, request_id, *, timeout=None):
        # A disconnected API caller does not cancel accepted native work.
        return await asyncio.shield(self._ensure_job(request_id, timeout=timeout))

    def start(self, request_id):
        """Schedule already committed input without waiting for the model's result."""
        return self._ensure_job(request_id)

    def _ensure_job(self, request_id, *, timeout=None):
        task = self.jobs.get(request_id)
        if task is None:
            task = asyncio.create_task(self._process(request_id, timeout=timeout))
            self.jobs[request_id] = task
            task.add_done_callback(lambda completed: self._forget(request_id, completed))
        return task

    def _forget(self, request_id, task):
        self.jobs.pop(request_id, None)
        self.live_work.pop(str(request_id), None)
        if not task.cancelled():
            task.exception()  # Retrieve errors even if every waiting caller disconnected.

    async def current(self, request_id):
        async with self.database.transaction() as connection:
            return await read(connection, request_id, self.settings.node_id)

    async def _process(self, request_id, *, timeout):
        turn = await self.current(request_id)
        if turn["attempted_at"] or turn["state"] != "pending":
            return turn
        async with self.database.transaction() as connection:
            rows = await (
                await connection.execute(
                    "SELECT hash,filename FROM hangar.file_in_conversation_entry "
                    "WHERE conversation_entry_id=%s ORDER BY position",
                    (turn["input_entry_id"],),
                )
            ).fetchall()
        try:
            await self.files.materialize([Attachment(**row) for row in rows])
        except ApiError as error:
            if error.status != 503:
                raise
            # The accepted input remains pending; no native attempt has occurred.
            return await self.current(request_id)
        try:
            # Share the short runtime administration lock with settings and creation.
            async with (
                self.commands.capacity,
                self.commands.claim(turn["instance_id"]) as connection,
            ):
                if connection is None:
                    return await self.current(request_id)
                async with connection.transaction():
                    turn = await read(connection, request_id, self.settings.node_id)
                    if turn["attempted_at"] or turn["state"] != "pending":
                        return turn
                provider, session = await self.runtime.bind(
                    turn["provider_thread_ref"],
                    Path(turn["workspace"]),
                    connector_id=turn["connector_id"],
                )
                effective = await provider.settings(
                    session, model=turn["model"], effort=turn["effort"]
                )
                if effective != {"model": turn["model"], "effort": turn["effort"]}:
                    raise ValueError("The provider did not confirm the saved turn settings")
                async with connection.transaction():
                    claimed = await (
                        await connection.execute(
                            "UPDATE hangar.thread_turn SET attempted_at=clock_timestamp(),"
                            "updated_at=clock_timestamp() WHERE id=%s AND state_id=1 "
                            "AND attempted_at IS NULL AND NOT EXISTS "
                            "(SELECT 1 FROM hangar.task_stop_fence "
                            "WHERE target_start_dispatch_id=%s "
                            "AND node_id=%s) RETURNING id",
                            (turn["id"], request_id, self.settings.node_id),
                        )
                    ).fetchone()
                    if not claimed:
                        return await read(connection, request_id, self.settings.node_id)
                    await self._instance_state(connection, turn, 5)
            # No pool connection or row lock is held while the model does its work.
            started = asyncio.Event()
            self.live_text[str(request_id)] = ""
            self.live_work[str(request_id)] = WorkCapture(request_id)
            self.live_targets[request_id] = (provider, session)
            native = asyncio.create_task(
                provider.run_turn(
                    session,
                    [{"type": "text", "text": turn["prompt"]}],
                    str(request_id),
                    timeout=timeout,
                    on_started=started.set,
                )
            )
            evidence = asyncio.create_task(started.wait())
            try:
                await asyncio.wait({native, evidence}, return_when=asyncio.FIRST_COMPLETED)
                if started.is_set():
                    await self._started(turn)
                result = await native
                if not started.is_set():
                    await self._started(turn)
                await self._complete(turn, result)
            finally:
                self.live_text.pop(str(request_id), None)
                self.live_targets.pop(request_id, None)
                self.decisions.expire(request_id)
                evidence.cancel()
                if not native.done():
                    native.cancel()
                await asyncio.gather(evidence, native, return_exceptions=True)
        except ThreadMissing:
            await self._error(
                turn,
                "thread_lost",
                "The coding tool confirmed permanent thread loss.",
                terminal=True,
            )
        except RequestTimeout:
            await self._error(
                turn,
                "timeout",
                "The coding tool timed out before confirming a complete result.",
                kind="timeout",
            )
        except asyncio.CancelledError:
            await self._error(
                turn, "execution_uncertain", "Hangar stopped before confirming the turn outcome."
            )
            raise
        except Exception:
            await self._error(
                turn,
                "execution_uncertain",
                "The coding tool could not confirm a complete turn outcome.",
            )
        return await self.current(request_id)

    async def _instance_state(self, connection, turn, status):
        await connection.execute(
            "UPDATE hangar.agent_instance SET status_id=%s,revision=revision+1,"
            "observed_at=clock_timestamp(),updated_at=clock_timestamp() "
            "WHERE id=%s AND ended_at IS NULL",
            (status, turn["instance_id"]),
        )

    async def _started(self, turn):
        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.thread_turn SET state_id=2,"
                "started_at=COALESCE(started_at,clock_timestamp()),"
                "updated_at=clock_timestamp() WHERE id=%s AND state_id IN (1,2)",
                (turn["id"],),
            )
            await self._instance_state(connection, turn, 3)
        self.changed.set()

    async def _complete(self, turn, result):
        if result.safety_stop:
            await self._safety_stop(turn, result)
            return
        attachments = []
        decision = None
        if turn["task_id"] and turn.get("delivery_operation") != "notice":
            try:
                decision = TurnDecision.model_validate_json(result.text)
                attachments = decision.payload.attachments
            except ValidationError:
                pass  # Preserve raw output; the queue holds a malformed outcome for inspection.
        async with self.database.transaction() as connection:
            draft = EntryDraft(
                kind="result",
                actor={"kind": "agent", "id": turn["instance_id"]},
                text=result.text,
                attachments=attachments,
                provider_turn_ref=result.message_id,
                source_message_id=turn.get("source_message_id"),
                task_id=turn["task_id"],
                dispatch_id=turn["dispatch_id"],
            )
            validation_error = None
            try:
                async with connection.transaction():
                    output = await append(connection, turn["conversation_id"], draft)
            except ForeignKeyViolation as error:
                if error.diag.constraint_name != "file_in_conversation_entry_hash_fkey":
                    raise
                # An invented/unpublished hash must not lose the native result or create a
                # dangling file reference. The exact JSON stays visible, with its outcome held.
                validation_error = "unknown_attachment"
                output = await append(
                    connection,
                    turn["conversation_id"],
                    draft.model_copy(update={"attachments": []}),
                )
            await queue(
                connection, turn, output["id"], result.text, validation_error=validation_error
            )
            if turn.get("delivery_operation") != "notice" and turn["commander_text"] is None:
                await enqueue_chat(connection, turn["instance_id"], output["id"])
            await connection.execute(
                "UPDATE hangar.thread_turn SET state_id=3,completed_at=clock_timestamp(),"
                "output_entry_id=%s,provider_turn_ref=%s,stop_reason=%s,usage=%s,work=%s,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (
                    output["id"],
                    result.message_id,
                    result.stop_reason,
                    Jsonb(result.usage) if result.usage is not None else None,
                    self._saved_work(turn),
                    turn["id"],
                ),
            )
            await self._instance_state(
                connection, turn, 4 if decision and decision.kind == "paused" else 2
            )
        self.changed.set()

    async def _safety_stop(self, turn, result):
        text = result.text or "The coding tool reported a provider safety stop."
        async with self.database.transaction() as connection:
            output = await append(
                connection,
                turn["conversation_id"],
                EntryDraft(
                    kind="safety_error",
                    actor={"kind": "system"},
                    text=text,
                    attachments=[],
                    provider_turn_ref=result.message_id,
                    source_message_id=turn.get("source_message_id"),
                    task_id=turn["task_id"],
                    dispatch_id=turn["dispatch_id"],
                ),
            )
            await queue(connection, turn, output["id"], text, error_kind="provider_safety_stop")
            if turn.get("delivery_operation") != "notice" and turn["commander_text"] is None:
                await enqueue_chat(connection, turn["instance_id"], output["id"])
            await connection.execute(
                "UPDATE hangar.thread_turn SET state_id=3,completed_at=clock_timestamp(),"
                "output_entry_id=%s,provider_turn_ref=%s,stop_reason=%s,usage=%s,work=%s,"
                "error_code='provider_safety_stop',updated_at=clock_timestamp() WHERE id=%s",
                (
                    output["id"],
                    result.message_id,
                    result.stop_reason,
                    Jsonb(result.usage) if result.usage is not None else None,
                    self._saved_work(turn),
                    turn["id"],
                ),
            )
            await self._instance_state(connection, turn, 2)
        self.changed.set()

    async def _error(self, turn, code, text, *, kind="error", terminal=False):
        async with self.database.transaction() as connection:
            await connection.execute(
                "SELECT id FROM hangar.thread_turn WHERE id=%s FOR UPDATE", (turn["id"],)
            )
            latest = await read(connection, turn["request_id"], self.settings.node_id)
            if latest["state"] in ("completed", "rejected") or latest["error_code"]:
                return
            output = await append(
                connection,
                turn["conversation_id"],
                EntryDraft(
                    kind=kind,
                    actor={"kind": "system"},
                    text=text,
                    attachments=[],
                    source_message_id=turn.get("source_message_id"),
                    task_id=turn["task_id"],
                    dispatch_id=turn["dispatch_id"],
                ),
            )
            await queue(
                connection,
                turn,
                output["id"],
                text,
                error_kind="provider_safety_stop" if kind == "safety_error" else "execution_error",
            )
            if turn.get("delivery_operation") != "notice" and turn["commander_text"] is None:
                await enqueue_chat(connection, turn["instance_id"], output["id"])
            await connection.execute(
                "UPDATE hangar.thread_turn SET state_id=%s,output_entry_id=%s,"
                "error_code=%s,work=%s,"
                "completed_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (
                    5 if terminal else 4,
                    output["id"],
                    code,
                    self._saved_work(turn),
                    terminal,
                    turn["id"],
                ),
            )
            if terminal:
                await record_thread_loss(connection, turn["instance_id"], self.settings.node_id)
            else:
                await self._instance_state(connection, turn, 5)
        self.changed.set()

    async def recover_interrupted(self):
        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.coding_request r SET closed_at=now() FROM hangar.thread_turn t "
                "JOIN hangar.agent_instance a ON a.id=t.instance_id "
                "WHERE r.turn_id=t.id AND r.closed_at IS NULL AND a.node_id=%s",
                (self.settings.node_id,),
            )
            turns = await (
                await connection.execute(
                    "SELECT t.request_id FROM hangar.thread_turn t "
                    "JOIN hangar.agent_instance a ON a.id=t.instance_id "
                    "WHERE a.node_id=%s AND t.state_id IN (1,2) AND t.attempted_at IS NOT NULL",
                    (self.settings.node_id,),
                )
            ).fetchall()
        for row in turns:
            turn = await self.current(row["request_id"])
            await self._error(
                turn, "execution_uncertain", "Hangar restarted before confirming the turn outcome."
            )

    async def run(self):
        await self.recover_interrupted()
        while True:
            async with self.database.transaction() as connection:
                pending = await (
                    await connection.execute(
                        "SELECT t.request_id FROM hangar.thread_turn t "
                        "JOIN hangar.agent_instance a ON a.id=t.instance_id "
                        "WHERE a.node_id=%s AND a.ended_at IS NULL AND t.state_id=1 "
                        "AND t.attempted_at IS NULL ORDER BY t.created_at,t.id LIMIT 100",
                        (self.settings.node_id,),
                    )
                ).fetchall()
            for turn in pending:
                self._ensure_job(turn["request_id"])
            await asyncio.sleep(30)

    async def close(self):
        tasks = list(self.jobs.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
