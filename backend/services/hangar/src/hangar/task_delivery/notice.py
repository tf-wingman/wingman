"""Record a follower's exact input once, independently of Task worker eligibility."""

import hashlib

from psycopg.types.json import Jsonb
from wingman_wire.database import canonical, fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Notice

from hangar.agent_harness.service_context import service_guidance
from hangar.agent_harness.turn import bound_instance, prepare
from hangar.conversation.record import EntryDraft, append
from hangar.shared_memory.prompt import recall_guidance
from hangar.task_delivery.admission import existing_delivery
from hangar.task_delivery.files import AttachmentCache


async def require_notice(connection, settings, frame, body):
    source = await (
        await connection.execute(
            "SELECT * FROM formation.follower_notice WHERE id=%s",
            (frame.dispatch_id,),
        )
    ).fetchone()
    if (
        not source
        or source["node_id"] != settings.node_id
        or source["agent_id"] != frame.agent_id
        or source["body"] != body
        or source["state_id"] not in (1, 2)
    ):
        raise ApiError(409, "notice_mismatch", "Use the exact committed notice for this node")


async def accept_notice(database, settings, frame: Notice, *, files=None):
    body = frame.model_dump(mode="json")
    digest = fingerprint(body)
    async with database.transaction() as connection:
        existing = await existing_delivery(connection, settings, frame, digest)
        if existing:
            return existing
        await require_notice(connection, settings, frame, body)
    manifest = await (files or AttachmentCache(settings)).materialize(frame.payload.attachments)
    lock = int.from_bytes(
        hashlib.sha256(f"dispatch:{frame.dispatch_id}".encode()).digest()[:8], signed=True
    )
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
        existing = await existing_delivery(connection, settings, frame, digest)
        if existing:
            return existing
        await require_notice(connection, settings, frame, body)
        instance = await bound_instance(connection, settings, frame.agent_id)
        if not instance or instance["ended_at"] or not instance["provider_thread_ref"]:
            raise ApiError(409, "follower_not_ready", "A notice requires a live bound agent")
        if instance["node_retired"] or instance["spawning_fenced"]:
            raise ApiError(409, "node_fenced", "This node is fenced for new execution")
        if instance["base_group_id"] == 4:
            assignment = await (
                await connection.execute(
                    "SELECT agent_id FROM formation.worker_assignment "
                    "WHERE task_id=%s AND agent_id=%s LIMIT 1",
                    (frame.task_id, frame.agent_id),
                )
            ).fetchone()
            if not assignment:
                raise ApiError(
                    409, "task_binding_mismatch", "A Drone follows only its lifetime Task"
                )
        pending = await (
            await connection.execute(
                "SELECT id FROM hangar.thread_turn WHERE instance_id=%s AND state_id IN (1,2,4)",
                (frame.agent_id,),
            )
        ).fetchone()
        if instance["status_id"] != 2 or pending:
            raise ApiError(
                503, "follower_busy", "The follower has not released its turn", retryable=True
            )
        instructions = (
            "Formation follower notice. This input does not assign you a Task worker role.\n"
            "Your final reply is stored only in Conversation, with no automatic Task or chat post. "
            "If action is needed, use the owning service API explicitly. "
            "For a meaningful Task update, POST an entry with your actor, an appendage kind "
            "such as comment, question or progress, and payload {comment,attachments}. "
            "Do not supply a worker role or start_dispatch_id for a follower update. "
            "Use an Idempotency-Key stable for that update. To contact the Commander, use "
            "Hangar POST /chat/outbox explicitly; omit source_message_id for a follow-up. "
            "An acknowledgement requires neither call.\n"
            + canonical(body)
            + "\nLocal attachments:\n"
            + canonical(manifest)
        )
        prompt = prepare(
            instance,
            instructions,
            source_label="Formation Task notice",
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
                attachments=frame.payload.attachments,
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
        return await (
            await connection.execute(
                "INSERT INTO hangar.task_delivery "
                "(dispatch_id,instance_id,node_id,task_id,source_entry_id,source_sequence,operation,"
                "request_fingerprint,body,input_entry_id) "
                "VALUES (%s,%s,%s,%s,%s,%s,'notice',%s,%s,%s) RETURNING *",
                (
                    frame.dispatch_id,
                    frame.agent_id,
                    settings.node_id,
                    frame.task_id,
                    frame.source_entry_id,
                    frame.source_sequence,
                    digest,
                    Jsonb(body),
                    entry["id"],
                ),
            )
        ).fetchone()
