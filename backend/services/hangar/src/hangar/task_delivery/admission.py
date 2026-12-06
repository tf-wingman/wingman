"""Reject foreign Task input before the Drone's Conversation or provider thread can change."""

import hashlib

from psycopg.types.json import Jsonb
from wingman_wire.database import fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Dispatch

from hangar.agent_harness.service_context import service_guidance
from hangar.agent_harness.turn import bound_instance, prepare
from hangar.conversation.record import EntryDraft, append
from hangar.shared_memory.prompt import recall_guidance
from hangar.task_delivery.files import AttachmentCache
from hangar.task_delivery.prompt import attachment_refs, instructions


async def existing_delivery(connection, settings, frame, digest):
    existing = await (
        await connection.execute(
            "SELECT * FROM hangar.task_delivery WHERE dispatch_id=%s", (frame.dispatch_id,)
        )
    ).fetchone()
    if existing and (
        existing["request_fingerprint"] != digest or existing["node_id"] != settings.node_id
    ):
        raise ApiError(409, "dispatch_conflict", "Dispatch ID was already used for another input")
    return existing


async def require_assignment(connection, settings, frame, body):
    await require_no_safety_stop(connection, frame.task_id)
    fenced = await (
        await connection.execute(
            "SELECT id FROM hangar.task_stop_fence "
            "WHERE target_start_dispatch_id=%s AND node_id=%s",
            (frame.dispatch_id, settings.node_id),
        )
    ).fetchone()
    if fenced:
        raise ApiError(409, "execution_stopped", "This execution has a permanent stop fence")
    assignment = await (
        await connection.execute(
            "SELECT * FROM formation.worker_assignment "
            "WHERE agent_id=%s AND task_id=%s AND role=%s",
            (frame.agent_id, frame.task_id, frame.role),
        )
    ).fetchone()
    if not assignment or assignment["node_id"] != settings.node_id:
        raise ApiError(
            409,
            "task_binding_mismatch",
            "The Drone is not assigned to this Task and role on this node",
        )
    waiting = {"assignee": (1,), "tester": (3, 7), "fixer": (5,)}
    working = {"assignee": 2, "tester": 4, "fixer": 6}
    statuses = (8, working[frame.role]) if frame.operation == "resume" else waiting[frame.role]
    if (
        assignment["active_dispatch_id"] != frame.dispatch_id
        or assignment["status_id"] not in statuses
    ):
        raise ApiError(
            409, "dispatch_not_eligible", "This start is not the current eligible execution"
        )
    if assignment["active_dispatch_body"] != body:
        raise ApiError(
            409,
            "dispatch_content_mismatch",
            "Payload differs from the authoritative Formation dispatch",
        )


async def require_no_safety_stop(connection, task_id):
    safety = await (
        await connection.execute(
            "SELECT t.id FROM hangar.thread_turn t "
            "JOIN hangar.task_delivery d ON d.dispatch_id=t.request_id "
            "WHERE d.task_id=%s AND d.operation IN ('start','resume') "
            "AND t.error_code='provider_safety_stop' LIMIT 1",
            (task_id,),
        )
    ).fetchone()
    if safety:
        raise ApiError(
            409, "provider_safety_stop", "This Task has a confirmed provider safety stop"
        )


async def accept_start(database, settings, frame: Dispatch, *, files=None):
    body = frame.model_dump(mode="json")
    digest = fingerprint(body)
    async with database.transaction() as connection:
        existing = await existing_delivery(connection, settings, frame, digest)
        if existing:
            return existing
        if frame.operation not in ("start", "resume"):
            raise ApiError(
                503, "dispatch_phase_unavailable", "This delivery phase is not available yet"
            )
        await require_assignment(connection, settings, frame, body)
    attachments = attachment_refs(frame)
    # Network and disk preparation never hold a database connection or acceptance lock.
    manifest = await (files or AttachmentCache(settings)).materialize(attachments)
    lock = int.from_bytes(
        hashlib.sha256(f"dispatch:{frame.dispatch_id}".encode()).digest()[:8], signed=True
    )
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
        existing = await existing_delivery(connection, settings, frame, digest)
        if existing:
            return existing
        await require_assignment(connection, settings, frame, body)
        instance = await bound_instance(connection, settings, frame.agent_id)
        # A prior turn can complete while this admission waits for the instance row.
        await require_no_safety_stop(connection, frame.task_id)
        if instance and instance["status_id"] in (3, 5):
            raise ApiError(
                503,
                "worker_busy",
                "The previous execution has not released this Drone",
                retryable=True,
            )
        if (
            not instance
            or instance["base_group_id"] != 4
            or instance["status_id"] not in ((2, 4) if frame.operation == "resume" else (2,))
            or not instance["provider_thread_ref"]
        ):
            raise ApiError(409, "worker_not_ready", "Task work requires an idle bound Drone")
        if instance["node_retired"] or instance["spawning_fenced"]:
            raise ApiError(409, "node_fenced", "This node is fenced for new execution")
        pending = await (
            await connection.execute(
                "SELECT id FROM hangar.thread_turn WHERE instance_id=%s AND state_id IN (1,2,4)",
                (frame.agent_id,),
            )
        ).fetchone()
        if pending:
            raise ApiError(
                409, "turn_pending", "This Drone already has pending, active or uncertain work"
            )
        tester = await (
            await connection.execute(
                "SELECT agent_id FROM formation.worker_assignment "
                "WHERE task_id=%s AND role='tester'",
                (frame.task_id,),
            )
        ).fetchone()
        prompt = prepare(
            instance,
            instructions(
                frame,
                tested=bool(tester),
                files=manifest,
                file_store_url=settings.file_store_url,
                ca_file=settings.tls.ca_file,
            ),
            source_label="Formation Task",
            additional_instructions="\n\n".join(
                filter(
                    None, [service_guidance(settings, frame.agent_id), recall_guidance(settings)]
                )
            ),
        )
        entry = await append(
            connection,
            instance["conversation_id"],
            EntryDraft(
                kind="input",
                actor={"kind": "system"},
                text=prompt,
                attachments=attachments,
                task_id=frame.task_id,
                dispatch_id=frame.dispatch_id,
                source_task_entry_id=frame.source_entry_id,
            ),
        )
        await connection.execute(
            "INSERT INTO hangar.thread_turn "
            "(request_id,request_fingerprint,instance_id,input_entry_id,model,effort) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (
                frame.dispatch_id,
                digest,
                frame.agent_id,
                entry["id"],
                instance["model"],
                instance["effort"],
            ),
        )
        delivery = await (
            await connection.execute(
                "INSERT INTO hangar.task_delivery "
                "(dispatch_id,instance_id,node_id,task_id,source_entry_id,source_sequence,operation,"
                "request_fingerprint,body,input_entry_id) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                (
                    frame.dispatch_id,
                    frame.agent_id,
                    settings.node_id,
                    frame.task_id,
                    frame.source_entry_id,
                    frame.source_sequence,
                    frame.operation,
                    digest,
                    Jsonb(body),
                    entry["id"],
                ),
            )
        ).fetchone()
        return delivery
