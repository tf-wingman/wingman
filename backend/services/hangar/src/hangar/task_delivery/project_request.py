"""Admit a committed Formation request on the assigned Project Manager."""

from wingman_wire.database import canonical, fingerprint
from wingman_wire.errors import ApiError

from hangar.agent_harness.service_context import service_guidance
from hangar.agent_harness.turn import bound_instance, prepare
from hangar.conversation.record import EntryDraft, append
from hangar.shared_memory.prompt import recall_guidance
from hangar.task_delivery.files import AttachmentCache


async def accept(database, settings, frame, *, files=None):
    body = frame.model_dump(mode="json")
    digest = fingerprint(body)
    async with database.transaction() as connection:
        source = await (
            await connection.execute(
                "SELECT body FROM formation.manager_request WHERE id=%s AND node_id=%s "
                "AND manager_id=%s AND project_id=%s",
                (frame.request_id, settings.node_id, frame.manager_id, frame.project_id),
            )
        ).fetchone()
        if not source or source["body"] != body:
            raise ApiError(409, "project_request_mismatch", "Use the committed Formation request")
    cache = files or AttachmentCache(settings)
    manifest = await cache.materialize(frame.payload.attachments)
    async with database.transaction() as connection:
        instance = await bound_instance(connection, settings, frame.manager_id)
        if (
            not instance
            or instance["base_group_id"] != 3
            or instance["project_id"] != frame.project_id
            or instance["ended_at"]
            or instance["node_retired"]
            or instance["spawning_fenced"]
            or not instance["provider_thread_ref"]
        ):
            raise ApiError(
                409, "manager_unavailable", "This Project's bound manager is unavailable"
            )
        existing = await (
            await connection.execute(
                "SELECT request_fingerprint FROM hangar.thread_turn WHERE request_id=%s",
                (frame.request_id,),
            )
        ).fetchone()
        if existing:
            if existing["request_fingerprint"] != digest:
                raise ApiError(409, "request_conflict", "Request ID belongs to another input")
            return
        pending = await (
            await connection.execute(
                "SELECT 1 FROM hangar.thread_turn WHERE instance_id=%s AND state_id IN (1,2,4)",
                (frame.manager_id,),
            )
        ).fetchone()
        if pending or instance["status_id"] != 2:
            raise ApiError(
                503, "manager_busy", "The Project Manager is still working", retryable=True
            )
        guidance = "\n\n".join(
            filter(
                None,
                [
                    service_guidance(settings, frame.manager_id),
                    recall_guidance(settings),
                    "Handle this request as the Project Manager. Include this project_request_id "
                    f"{frame.request_id} on each Task you create for the request. Use a stable "
                    "Idempotency-Key for each operation and report its actual result.\n"
                    f"Project ID {frame.project_id}\nLocal attachments {canonical(manifest)}",
                ],
            )
        )
        entry = await append(
            connection,
            instance["conversation_id"],
            EntryDraft(
                kind="input",
                actor=frame.actor,
                dispatch_id=frame.request_id,
                commander_text=frame.payload.comment if frame.actor.kind == "commander" else None,
                text=prepare(
                    instance,
                    frame.payload.comment,
                    source_label="Formation Project request",
                    additional_instructions=guidance,
                ),
                attachments=frame.payload.attachments,
            ),
        )
        await connection.execute(
            "INSERT INTO hangar.thread_turn "
            "(request_id,request_fingerprint,instance_id,input_entry_id,model,effort) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (
                frame.request_id,
                digest,
                frame.manager_id,
                entry["id"],
                instance["model"],
                instance["effort"],
            ),
        )
