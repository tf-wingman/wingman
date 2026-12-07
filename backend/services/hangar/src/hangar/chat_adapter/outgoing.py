"""Record reply intent with the Conversation and claim each network write before sending."""

import asyncio
from pathlib import Path

from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment

from hangar.chat_adapter.inbox import destination
from hangar.chat_adapter.transport import TransportError, text_parts


async def enqueue(connection, instance_id, entry_id):
    row = await (
        await connection.execute(
            "SELECT e.source_message_id,e.text FROM hangar.conversation_entry e "
            "JOIN hangar.conversation c ON c.id=e.conversation_id "
            "JOIN hangar.agent_instance a ON a.id=c.instance_id "
            "WHERE e.id=%s AND a.id=%s AND a.base_group_id IN (1,2) AND e.kind_id<>1 "
            "AND (e.source_message_id IS NOT NULL OR EXISTS "
            "(SELECT 1 FROM hangar.chat_account b WHERE b.instance_id=a.id)) "
            "AND (e.text<>'' OR EXISTS (SELECT 1 FROM hangar.file_in_conversation_entry f "
            "WHERE f.conversation_entry_id=e.id))",
            (entry_id, instance_id),
        )
    ).fetchone()
    if row is None:
        return None
    await connection.execute(
        "INSERT INTO hangar.outgoing_message (instance_id,conversation_entry_id,source_message_id) "
        "VALUES (%s,%s,%s) ON CONFLICT (conversation_entry_id) DO NOTHING",
        (instance_id, entry_id, row["source_message_id"]),
    )
    saved = await (
        await connection.execute(
            "SELECT id FROM hangar.outgoing_message WHERE conversation_entry_id=%s",
            (entry_id,),
        )
    ).fetchone()
    return saved["id"]


class Outgoing:
    def __init__(self, database, settings, files, adapters):
        self.database, self.settings, self.files, self.adapters = (
            database,
            settings,
            files,
            adapters,
        )

    async def prepare(self, message_id):
        async with self.database.transaction() as connection:
            message = await (
                await connection.execute(
                    "SELECT m.*,e.text FROM hangar.outgoing_message m "
                    "JOIN hangar.conversation_entry e ON e.id=m.conversation_entry_id "
                    "JOIN hangar.agent_instance a ON a.id=m.instance_id "
                    "WHERE m.id=%s AND a.node_id=%s FOR UPDATE OF m",
                    (message_id, self.settings.node_id),
                )
            ).fetchone()
            if not message or message["state_id"] not in (1, 2):
                return None
            parts = await (
                await connection.execute(
                    "SELECT *,(retry_at IS NULL OR retry_at<=clock_timestamp()) AS due "
                    "FROM hangar.outgoing_part WHERE message_id=%s ORDER BY position",
                    (message_id,),
                )
            ).fetchall()
            if not parts:
                attachments = await (
                    await connection.execute(
                        "SELECT hash,filename FROM hangar.file_in_conversation_entry "
                        "WHERE conversation_entry_id=%s ORDER BY position",
                        (message["conversation_entry_id"],),
                    )
                ).fetchall()
                items = [
                    {"kind": "text", "text": part} for part in text_parts(message["text"], 2000)
                ]
                items += [{"kind": "file", **row} for row in attachments]
                for position, item in enumerate(items):
                    await connection.execute(
                        "INSERT INTO hangar.outgoing_part "
                        "(message_id,position,kind,text,hash,filename) "
                        "VALUES (%s,%s,%s,%s,%s,%s)",
                        (
                            message_id,
                            position,
                            item["kind"],
                            item.get("text"),
                            item.get("hash"),
                            item.get("filename"),
                        ),
                    )
                parts = await (
                    await connection.execute(
                        "SELECT *,true AS due FROM hangar.outgoing_part "
                        "WHERE message_id=%s ORDER BY position",
                        (message_id,),
                    )
                ).fetchall()
            return message, parts

    async def defer(self, message_id, part_id, code):
        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.outgoing_message SET error_code=%s,updated_at=clock_timestamp() "
                "WHERE id=%s AND state_id IN (1,2)",
                (code, message_id),
            )
            await connection.execute(
                "UPDATE hangar.outgoing_part SET retry_at=clock_timestamp()+interval '2 seconds',"
                "error_code=%s,updated_at=clock_timestamp() WHERE id=%s AND state_id=1",
                (code, part_id),
            )

    async def claim(self, message_id, part_id):
        async with self.database.transaction() as connection:
            message = await (
                await connection.execute(
                    "SELECT * FROM hangar.outgoing_message WHERE id=%s FOR UPDATE",
                    (message_id,),
                )
            ).fetchone()
            if message["state_id"] not in (1, 2):
                return None
            part = await (
                await connection.execute(
                    "SELECT *,(retry_at IS NULL OR retry_at<=clock_timestamp()) AS due "
                    "FROM hangar.outgoing_part WHERE message_id=%s AND state_id<>3 "
                    "ORDER BY position LIMIT 1 FOR UPDATE",
                    (message_id,),
                )
            ).fetchone()
            if not part or part["id"] != part_id or part["state_id"] != 1 or not part["due"]:
                return None
            if message["source_message_id"] or message["account_id"] is None:
                route = await destination(
                    connection,
                    message["instance_id"],
                    source_message_id=message["source_message_id"],
                )
            else:
                route = {
                    "account_id": message["account_id"],
                    "dm_id": message["dm_id"],
                    "topic_id": None,
                }
            adapter = self.adapters.get(route["account_id"])
            if adapter is None:
                await connection.execute(
                    "UPDATE hangar.outgoing_part "
                    "SET retry_at=clock_timestamp()+interval '2 seconds' "
                    "WHERE id=%s",
                    (part_id,),
                )
                await connection.execute(
                    "UPDATE hangar.outgoing_message SET error_code='chat_account_unavailable',"
                    "updated_at=clock_timestamp() WHERE id=%s",
                    (message_id,),
                )
                return None
            await connection.execute(
                "UPDATE hangar.outgoing_message SET state_id=2,account_id=%s,dm_id=%s,"
                "selected_at=COALESCE(selected_at,clock_timestamp()),error_code=NULL,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (route["account_id"], route["dm_id"], message_id),
            )
            await connection.execute(
                "UPDATE hangar.outgoing_part SET state_id=2,"
                "first_attempt_at=COALESCE(first_attempt_at,clock_timestamp()),"
                "last_attempt_at=clock_timestamp(),attempt_count=attempt_count+1,"
                "retry_at=NULL,error_code=NULL,updated_at=clock_timestamp() WHERE id=%s",
                (part_id,),
            )
            return route, adapter

    async def finish(self, message_id, part_id, *, external_id=None, error=None):
        state = 3 if external_id else 4 if error.uncertain else 1 if error.retryable else 5
        code = error.code if error else None
        delay = max(2, error.retry_after or 2) if error else 0
        async with self.database.transaction() as connection:
            await connection.execute(
                "SELECT id FROM hangar.outgoing_message WHERE id=%s FOR UPDATE",
                (message_id,),
            )
            part = await (
                await connection.execute(
                    "SELECT state_id FROM hangar.outgoing_part WHERE id=%s FOR UPDATE",
                    (part_id,),
                )
            ).fetchone()
            if part["state_id"] != 2:
                return
            await connection.execute(
                "UPDATE hangar.outgoing_part SET state_id=%s,error_code=%s,external_message_id=%s,"
                "delivered_at=CASE WHEN %s=3 THEN clock_timestamp() END,"
                "retry_at=CASE WHEN %s=1 THEN clock_timestamp()+%s*interval '1 second' END,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (state, code, external_id, state, state, delay, part_id),
            )
            remaining = await (
                await connection.execute(
                    "SELECT count(*) AS count FROM hangar.outgoing_part "
                    "WHERE message_id=%s AND state_id<>3",
                    (message_id,),
                )
            ).fetchone()
            parent_state = 3 if remaining["count"] == 0 else 2 if state == 3 else state
            await connection.execute(
                "UPDATE hangar.outgoing_message SET state_id=%s,error_code=%s,"
                "delivered_at=CASE WHEN %s=3 THEN clock_timestamp() END,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (parent_state, code, parent_state, message_id),
            )

    async def process(self, message_id):
        while prepared := await self.prepare(message_id):
            message, parts = prepared
            part = next((item for item in parts if item["state_id"] != 3), None)
            if not part or part["state_id"] != 1 or not part["due"]:
                return
            attachments = [
                Attachment(hash=item["hash"], filename=item["filename"])
                for item in parts
                if item["kind"] == "file"
            ]
            try:
                manifest = await self.files.materialize(attachments)
            except ApiError as error:
                await self.defer(message_id, part["id"], error.body.code)
                return
            try:
                claimed = await self.claim(message_id, part["id"])
            except ApiError as error:
                await self.defer(message_id, part["id"], error.body.code)
                return
            if claimed is None:
                return
            route, adapter = claimed
            try:
                if part["kind"] == "text":
                    external_id = await adapter.send_text(
                        route["dm_id"],
                        part["text"],
                        request_id=part["id"],
                        topic_id=route["topic_id"],
                    )
                else:
                    path = next(item["path"] for item in manifest if item["hash"] == part["hash"])
                    external_id = await adapter.send_file(
                        route["dm_id"],
                        Path(path),
                        part["filename"],
                        request_id=part["id"],
                        topic_id=route["topic_id"],
                    )
            except asyncio.CancelledError:
                await asyncio.shield(
                    self.finish(
                        message_id,
                        part["id"],
                        error=TransportError("chat_send_interrupted", uncertain=True),
                    )
                )
                raise
            except TransportError as error:
                await self.finish(message_id, part["id"], error=error)
                return
            except Exception:
                await self.finish(
                    message_id,
                    part["id"],
                    error=TransportError("chat_send_unconfirmed", uncertain=True),
                )
                return
            if not isinstance(external_id, str) or not external_id:
                await self.finish(
                    message_id,
                    part["id"],
                    error=TransportError(
                        "chat_send_unconfirmed",
                        uncertain=True,
                    ),
                )
                return
            await self.finish(message_id, part["id"], external_id=external_id)

    async def recover(self, message_id=None):
        code = (
            "chat_send_uncertain_after_restart"
            if message_id is None
            else "chat_send_receipt_unconfirmed"
        )
        async with self.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.outgoing_part p SET state_id=4,"
                "error_code=%s,updated_at=clock_timestamp() "
                "FROM hangar.outgoing_message m JOIN hangar.agent_instance a ON a.id=m.instance_id "
                "WHERE p.message_id=m.id AND a.node_id=%s AND p.state_id=2 "
                "AND (%s::uuid IS NULL OR m.id=%s)",
                (code, self.settings.node_id, message_id, message_id),
            )
            await connection.execute(
                "UPDATE hangar.outgoing_message m SET state_id=4,"
                "error_code=%s,updated_at=clock_timestamp() "
                "FROM hangar.agent_instance a WHERE a.id=m.instance_id AND a.node_id=%s "
                "AND (%s::uuid IS NULL OR m.id=%s) AND m.state_id IN (1,2) AND EXISTS "
                "(SELECT 1 FROM hangar.outgoing_part p WHERE p.message_id=m.id AND p.state_id=4)",
                (code, self.settings.node_id, message_id, message_id),
            )
