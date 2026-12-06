"""Reject foreign Task input before the Drone's Conversation or provider thread can change."""

import hashlib

from psycopg.types.json import Jsonb
from wingman_wire.database import fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Dispatch

from hangar.agent_harness.turn import bound_instance, prepare
from hangar.conversation.record import EntryDraft, append
from hangar.task_delivery.prompt import attachment_refs, instructions


async def accept_start(database, settings, frame: Dispatch):
    body = frame.model_dump(mode="json")
    digest = fingerprint(body)
    lock = int.from_bytes(
        hashlib.sha256(f"dispatch:{frame.dispatch_id}".encode()).digest()[:8], signed=True
    )
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
        existing = await (
            await connection.execute(
                "SELECT * FROM hangar.task_delivery WHERE dispatch_id=%s", (frame.dispatch_id,)
            )
        ).fetchone()
        if existing:
            if existing["request_fingerprint"] != digest or existing["node_id"] != settings.node_id:
                raise ApiError(
                    409, "dispatch_conflict", "Dispatch ID was already used for another input"
                )
            return existing
        if frame.operation != "start":
            raise ApiError(
                503, "dispatch_phase_unavailable", "This delivery phase is not available yet"
            )
        if attachment_refs(frame):
            # A handoff must not silently discard files in its scope or history either.
            raise ApiError(
                503, "attachment_delivery_pending", "Attachment transfer is not available yet"
            )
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
        if (
            assignment["active_dispatch_id"] != frame.dispatch_id
            or assignment["status_id"] not in waiting[frame.role]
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
        instance = await bound_instance(connection, settings, frame.agent_id)
        if (
            not instance
            or instance["base_group_id"] != 4
            or instance["status_id"] != 2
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
            instance, instructions(frame, tested=bool(tester)), source_label="Formation Task"
        )
        entry = await append(
            connection,
            instance["conversation_id"],
            EntryDraft(
                kind="input",
                actor={"kind": "system"},
                text=prompt,
                attachments=[],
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
