"""Page immutable messages with frozen routing metadata, without copying transcript text."""

import base64
import binascii
from bisect import bisect_left, bisect_right
from typing import Literal
from uuid import UUID

from pydantic import Field
from wingman_wire.database import canonical, fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.models import WireModel
from wingman_wire.paging import Snapshots

from hangar.conversation import metadata as delivery_metadata
from hangar.conversation.views import EntryView


class Cursor(WireModel):
    snapshot: UUID
    direction: Literal["before", "after"]
    anchor: int = Field(ge=0, strict=True)


def encode(snapshot, direction, anchor):
    return base64.urlsafe_b64encode(
        canonical({"snapshot": snapshot, "direction": direction, "anchor": anchor}).encode()
    ).decode()


def decode(value):
    try:
        return Cursor.model_validate_json(base64.urlsafe_b64decode(value.encode()))
    except (ValueError, TypeError, binascii.Error) as error:
        raise ApiError(422, "invalid_cursor", "Invalid transcript cursor") from error


async def window(database, connection, cluster_id, conversation_id, query):
    owner = await (
        await connection.execute(
            "SELECT c.instance_id FROM hangar.conversation c "
            "JOIN hangar.agent_instance a ON a.id=c.instance_id "
            "WHERE c.id=%s AND a.cluster_id=%s",
            (conversation_id, cluster_id),
        )
    ).fetchone()
    if owner is None:
        raise ApiError(404, "unknown_conversation", "Conversation does not belong to this cluster")
    cursor = decode(query.cursor) if query.cursor else None
    if cursor and query.snapshot and query.snapshot != cursor.snapshot:
        raise ApiError(
            422, "cursor_query_mismatch", "Cursor belongs to another transcript snapshot"
        )
    snapshot_id = cursor.snapshot if cursor else query.snapshot
    snapshots = Snapshots(database)
    scope = {"conversation_entries": str(conversation_id)}
    if snapshot_id:
        snapshot = await snapshots.load(connection, snapshot_id)
        if snapshot["query_hash"] != fingerprint(scope):
            raise ApiError(422, "cursor_query_mismatch", "Cursor belongs to another Conversation")
    else:
        # The large immutable text/attachments remain in their original tables. Only
        # identity and mutable relationship metadata are frozen for subsequent pages.
        metadata = await delivery_metadata.read(connection, conversation_id)
        snapshot = await snapshots.create(connection, scope, metadata)
    records = snapshot["rows"]
    sequences = [row["sequence"] for row in records]
    size = len(records)
    limit = query.limit
    before = cursor.anchor if cursor and cursor.direction == "before" else query.before
    after = cursor.anchor if cursor and cursor.direction == "after" else query.after
    if before is not None:
        end = bisect_left(sequences, before)
        start = max(0, end - limit)
    elif after is not None:
        start = bisect_right(sequences, after)
        end = min(size, start + limit)
    elif query.around is not None or query.around_entry_id is not None:
        anchor = (
            next(
                (
                    index
                    for index, row in enumerate(records)
                    if str(row["id"]) == str(query.around_entry_id)
                ),
                size,
            )
            if query.around_entry_id is not None
            else bisect_left(sequences, query.around)
        )
        if anchor == size or (query.around is not None and sequences[anchor] != query.around):
            raise ApiError(
                404, "unknown_anchor", "Transcript entry does not exist in this snapshot"
            )
        start = min(max(0, anchor - limit // 2), max(0, size - limit))
        end = min(size, start + limit)
    else:
        start = max(0, size - limit)
        end = size
    selected = records[start:end]
    metadata = {row["id"]: row for row in selected}
    rows = await (
        await connection.execute(
            "SELECT e.*,k.code AS kind,a.code AS actor_kind,m.text AS source_text,"
            "t.work->'summary' AS work,"
            "COALESCE((SELECT jsonb_agg("
            "jsonb_build_object('hash',f.hash,'filename',f.filename) ORDER BY f.position) "
            "FROM hangar.file_in_conversation_entry f "
            "WHERE f.conversation_entry_id=e.id),'[]'::jsonb) "
            "AS attachments FROM hangar.conversation_entry e "
            "JOIN hangar.conversation_entry_kind k ON k.id=e.kind_id "
            "JOIN hangar.conversation_actor_kind a ON a.id=e.actor_kind_id "
            "LEFT JOIN hangar.thread_turn t ON t.output_entry_id=e.id "
            "LEFT JOIN hangar.inbound_message m ON k.code='input' AND m.id=e.source_message_id "
            "AND m.instance_id=%s "
            "WHERE e.id=ANY(%s::uuid[]) ORDER BY e.sequence",
            (owner["instance_id"], [row["id"] for row in selected]),
        )
    ).fetchall()
    items = []
    for row in rows:
        frozen = metadata[str(row["id"])]
        task = None
        if row["task_id"]:
            task = {
                "task_id": row["task_id"],
                "entry_id": frozen["task_entry_id"] or row["source_task_entry_id"],
            }
        items.append(
            EntryView(
                id=row["id"],
                sequence=row["sequence"],
                kind=row["kind"],
                at=row["at"],
                actor={"kind": row["actor_kind"], "id": row["actor_agent_id"]},
                actor_label=frozen["actor_label"],
                text=row["text"],
                commander_text=row["commander_text"],
                source_text=row["source_text"],
                work=row["work"],
                attachments=row["attachments"],
                source_message_id=row["source_message_id"],
                dispatch_id=row["dispatch_id"],
                task_ref=task,
                dm=frozen.get("dm"),
                delivery_state=frozen.get("delivery_state"),
            ).model_dump(mode="json")
        )
    previous = None
    next_cursor = None
    if start > 0:
        previous = encode(
            snapshot["id"], "before", selected[0]["sequence"] if selected else sequences[-1] + 1
        )
    if end < size:
        next_cursor = encode(
            snapshot["id"], "after", selected[-1]["sequence"] if selected else sequences[0] - 1
        )
    return {
        "items": items,
        "previous_cursor": previous,
        "next_cursor": next_cursor,
        "as_of": snapshot["as_of"],
        "snapshot": snapshot["id"],
    }
