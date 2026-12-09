"""The caller commits Conversation entries with the work they make durable."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, Attachment, WireModel

EntryKind = Literal["input", "result", "question", "answer", "timeout", "safety_error", "error"]


class EntryDraft(WireModel):
    kind: EntryKind
    actor: Actor
    text: str
    commander_text: str | None = None
    attachments: list[Attachment]
    source_message_id: UUID | None = None
    dispatch_id: UUID | None = None
    task_id: UUID | None = None
    source_task_entry_id: UUID | None = None
    provider_turn_ref: str | None = None
    at: datetime | None = None


async def create(connection, instance_id):
    row = await (
        await connection.execute(
            "INSERT INTO hangar.conversation (instance_id) VALUES (%s) RETURNING id",
            (instance_id,),
        )
    ).fetchone()
    return row["id"]


async def append(connection, conversation_id, draft: EntryDraft):
    # Updating the head serializes all inputs/outcomes for this one lifetime stream.
    head = await (
        await connection.execute(
            "UPDATE hangar.conversation SET latest_sequence=latest_sequence+1,"
            "latest_at=COALESCE(%s,clock_timestamp()),updated_at=clock_timestamp() "
            "WHERE id=%s RETURNING latest_sequence,latest_at",
            (draft.at, conversation_id),
        )
    ).fetchone()
    if head is None:
        raise ApiError(404, "unknown_conversation", "Conversation ID is unknown")
    row = await (
        await connection.execute(
            "INSERT INTO hangar.conversation_entry "
            "(conversation_id,sequence,kind_id,actor_kind_id,actor_agent_id,text,commander_text,at,"
            "source_message_id,dispatch_id,task_id,source_task_entry_id,provider_turn_ref) "
            "VALUES (%s,%s,(SELECT id FROM hangar.conversation_entry_kind WHERE code=%s),"
            "(SELECT id FROM hangar.conversation_actor_kind WHERE code=%s),"
            "%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "RETURNING id,sequence,at",
            (
                conversation_id,
                head["latest_sequence"],
                draft.kind,
                draft.actor.kind,
                draft.actor.id,
                draft.text,
                draft.commander_text,
                head["latest_at"],
                draft.source_message_id,
                draft.dispatch_id,
                draft.task_id,
                draft.source_task_entry_id,
                draft.provider_turn_ref,
            ),
        )
    ).fetchone()
    for position, attachment in enumerate(draft.attachments):
        await connection.execute(
            "INSERT INTO hangar.file_in_conversation_entry "
            "(conversation_entry_id,hash,filename,position) VALUES (%s,%s,%s,%s)",
            (row["id"], attachment.hash, attachment.filename, position),
        )
    return row


async def link_task_result(connection, conversation_entry_id, task_id, task_entry_id):
    entry = await (
        await connection.execute(
            "SELECT task_id FROM hangar.conversation_entry WHERE id=%s",
            (conversation_entry_id,),
        )
    ).fetchone()
    if entry is None or entry["task_id"] != task_id:
        raise ApiError(409, "task_link_conflict", "Conversation outcome belongs to another Task")
    await connection.execute(
        "INSERT INTO hangar.conversation_entry_in_task_entry "
        "(conversation_entry_id,task_id,task_entry_id) VALUES (%s,%s,%s) "
        "ON CONFLICT (conversation_entry_id) DO NOTHING",
        (conversation_entry_id, task_id, task_entry_id),
    )
    row = await (
        await connection.execute(
            "SELECT task_id,task_entry_id FROM hangar.conversation_entry_in_task_entry "
            "WHERE conversation_entry_id=%s",
            (conversation_entry_id,),
        )
    ).fetchone()
    if (row["task_id"], row["task_entry_id"]) != (task_id, task_entry_id):
        raise ApiError(
            409, "task_link_conflict", "Conversation outcome already links to another Task entry"
        )
