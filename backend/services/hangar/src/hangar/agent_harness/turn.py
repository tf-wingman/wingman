"""Admission commits an exact prompt before any native coding-tool operation."""

import hashlib
from uuid import UUID

from pydantic import Field, model_validator
from wingman_wire.database import canonical, fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment, WireModel

from hangar.agent_harness.service_context import service_guidance
from hangar.chat_adapter.inbox import next_ready
from hangar.conversation.record import EntryDraft, append
from hangar.shared_memory.prompt import recall_guidance, source_guidance
from hangar.task_delivery.files import AttachmentCache


class CommanderText(WireModel):
    request_id: UUID
    instance_id: UUID
    text: str
    attachments: list[Attachment] = Field(default_factory=list)
    source_message_id: UUID | None = None
    coding_client: bool = False

    @model_validator(mode="after")
    def content(self):
        if not self.text and not self.attachments:
            raise ValueError("Supply message text or an attachment")
        if self.coding_client and self.source_message_id:
            raise ValueError("Coding input has its own reply destination")
        return self


async def read(connection, request_id, node_id):
    row = await (
        await connection.execute(
            "SELECT t.id,t.instance_id,t.request_id,t.request_fingerprint,t.input_entry_id,"
            "t.output_entry_id,t.state_id,t.model,t.effort,t.created_at,t.updated_at,t.attempted_at,"
            "t.started_at,t.completed_at,t.error_code,t.provider_turn_ref,t.stop_reason,t.usage,"
            "s.code AS state,v.id AS conversation_id,i.text AS prompt,i.commander_text,"
            "i.task_id,i.dispatch_id,i.source_message_id,d.operation AS delivery_operation,"
            "a.workspace,a.node_id,b.provider_thread_ref,b.connector_id,o.text AS output,"
            "to_jsonb(p) - 'actor_key' - 'idempotency_key' AS project_launch "
            "FROM hangar.thread_turn t JOIN hangar.turn_state s ON s.id=t.state_id "
            "JOIN hangar.agent_instance a ON a.id=t.instance_id "
            "JOIN hangar.conversation v ON v.instance_id=a.id "
            "JOIN hangar.conversation_entry i ON i.id=t.input_entry_id "
            "LEFT JOIN hangar.task_delivery d ON d.dispatch_id=i.dispatch_id "
            "LEFT JOIN hangar.thread_binding b ON b.instance_id=a.id "
            "LEFT JOIN hangar.conversation_entry o ON o.id=t.output_entry_id "
            "LEFT JOIN formation.coding_project_launch p ON i.commander_text IS NOT NULL "
            "AND a.base_group_id IN (1,2) AND p.actor_key='agent:' || a.id::text "
            "AND p.idempotency_key='coding:' || t.request_id::text "
            "WHERE t.request_id=%s AND a.node_id=%s",
            (request_id, node_id),
        )
    ).fetchone()
    if row is None:
        raise ApiError(404, "unknown_turn", "No turn belongs to this request on this node")
    return row


def prepare(instance, text, *, source_label="Commander message", additional_instructions=""):
    parts = [
        f"Wingman agent: {instance['label']} ({instance['id']})",
        f"Group: {instance['group_name']}",
        f"Workspace: {instance['workspace']}",
        "\nAgent instructions:\n" + instance["template_instructions"],
    ]
    if instance["harness_instructions"]:
        parts.append("Harness instructions:\n" + instance["harness_instructions"])
    if additional_instructions:
        parts.append(additional_instructions)
    parts.append(source_label + ":\n" + text)
    return "\n\n".join(parts)


async def bound_instance(connection, settings, instance_id):
    instance = await (
        await connection.execute(
            "SELECT a.*,g.name AS group_name,t.instructions AS template_instructions,"
            "h.instructions AS harness_instructions,v.id AS conversation_id,"
            "b.provider_thread_ref,n.deleted_at AS node_retired,n.spawning_fenced "
            "FROM hangar.agent_instance a "
            "JOIN hangar.agent_group_revision g ON g.id=a.group_revision_id "
            "JOIN hangar.agent_template_revision t ON t.id=a.template_revision_id "
            "JOIN hangar.harness_profile_revision h ON h.id=a.harness_revision_id "
            "JOIN hangar.conversation v ON v.instance_id=a.id "
            "JOIN hangar.node n ON n.id=a.node_id "
            "LEFT JOIN hangar.thread_binding b ON b.instance_id=a.id "
            "WHERE a.id=%s AND a.node_id=%s AND a.cluster_id=%s FOR UPDATE OF a",
            (instance_id, settings.node_id, settings.cluster_id),
        )
    ).fetchone()
    return instance


async def accept_commander_text(
    database, settings, request: CommanderText, *, attachment_directory=None
):
    digest = fingerprint(request.model_dump(mode="json", exclude_defaults=True))
    key = int.from_bytes(hashlib.sha256(str(request.request_id).encode()).digest()[:8], signed=True)
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
        existing = await (
            await connection.execute(
                "SELECT request_fingerprint FROM hangar.thread_turn WHERE request_id=%s",
                (request.request_id,),
            )
        ).fetchone()
        if existing:
            if existing["request_fingerprint"] != digest:
                raise ApiError(409, "request_conflict", "Request ID was used for another input")
            return await read(connection, request.request_id, settings.node_id)
        instance = await bound_instance(connection, settings, request.instance_id)
        if not instance:
            raise ApiError(404, "unknown_instance", "No instance belongs to this node")
        roles = (1, 2, 5) if request.coding_client else (1, 2)
        if instance["base_group_id"] not in roles:
            raise ApiError(409, "task_input_required", "Use this instance's Formation workflow")
        if (
            instance["status_id"] != 2
            or not instance["provider_thread_ref"]
            or instance["node_retired"]
            or instance["spawning_fenced"]
        ):
            raise ApiError(409, "instance_not_ready", "The instance cannot start another turn")
        active = await (
            await connection.execute(
                "SELECT id FROM hangar.thread_turn WHERE instance_id=%s AND state_id IN (1,2,4)",
                (request.instance_id,),
            )
        ).fetchone()
        if active:
            raise ApiError(409, "turn_pending", "A turn is already pending, active or uncertain")
        if request.coding_client:
            earlier = await (
                await connection.execute(
                    "SELECT 1 FROM hangar.inbound_message m JOIN hangar.inbound_delivery d "
                    "ON d.message_id=m.id WHERE m.instance_id=%s AND d.state_id<>3 LIMIT 1",
                    (request.instance_id,),
                )
            ).fetchone()
            if earlier:
                raise ApiError(
                    409, "message_not_ready", "Earlier chat input or attached files are pending"
                )
        if request.source_message_id:
            source = await next_ready(connection, request.instance_id)
            if source is None or source["id"] != request.source_message_id:
                raise ApiError(
                    409, "message_not_ready", "Earlier input or attached files are pending"
                )
            if source["text"] != request.text or source["attachments"] != [
                item.model_dump(mode="json") for item in request.attachments
            ]:
                raise ApiError(
                    409, "source_message_mismatch", "Use the exact original DM and files"
                )
        text = request.text
        if request.attachments:
            cache = AttachmentCache(settings)
            directory = (
                attachment_directory if attachment_directory is not None else cache.directory
            )
            text += "\n\nLocal attachments:\n" + canonical(
                [
                    {
                        "hash": item.hash,
                        "filename": item.filename,
                        "path": str(directory / item.hash),
                    }
                    for item in request.attachments
                ]
            )
        entry = await append(
            connection,
            instance["conversation_id"],
            EntryDraft(
                kind="input",
                actor={"kind": "commander"},
                commander_text=request.text if request.coding_client else None,
                text=prepare(
                    instance,
                    text,
                    additional_instructions="\n\n".join(
                        filter(
                            None,
                            [
                                service_guidance(
                                    settings,
                                    request.instance_id,
                                    user_facing=not request.coding_client,
                                    source_message_id=request.source_message_id,
                                    project_turn=(
                                        request.request_id
                                        if request.coding_client
                                        and instance["base_group_id"] in (1, 2)
                                        else None
                                    ),
                                ),
                                source_guidance(
                                    settings, request.instance_id, request.source_message_id
                                )
                                if request.source_message_id
                                else recall_guidance(settings),
                                "Use the template as guidance for direct coding for the Commander. "
                                "Report progress and results here in this Conversation."
                                if instance["base_group_id"] == 5
                                else "",
                            ],
                        )
                    ),
                ),
                attachments=request.attachments,
                source_message_id=request.source_message_id,
            ),
        )
        await connection.execute(
            "INSERT INTO hangar.thread_turn "
            "(request_id,request_fingerprint,instance_id,input_entry_id,model,effort) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (
                request.request_id,
                digest,
                request.instance_id,
                entry["id"],
                instance["model"],
                instance["effort"],
            ),
        )
        if request.source_message_id:
            await connection.execute(
                "UPDATE hangar.inbound_delivery SET state_id=3,prepared_entry_id=%s,"
                "updated_at=clock_timestamp() WHERE message_id=%s AND state_id=2",
                (entry["id"], request.source_message_id),
            )
        return await read(connection, request.request_id, settings.node_id)
