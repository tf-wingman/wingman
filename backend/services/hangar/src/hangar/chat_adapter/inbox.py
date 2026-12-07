"""Persist the original message before downloading files or preparing a coding-tool prompt."""

from typing import Literal
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import Field
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment, WireModel

Platform = Literal["telegram", "discord"]


class RemoteAttachment(WireModel):
    filename: str = Field(min_length=1, max_length=1024)
    remote_id: str = Field(min_length=1)


class Incoming(WireModel):
    account_id: UUID
    message_id: str = Field(min_length=1)
    dm_id: str = Field(min_length=1)
    sender_handle: str = Field(min_length=1)
    text: str
    attachments: list[RemoteAttachment]
    is_dm: bool = True
    mentioned_account_id: str | None = None
    topic_id: int | None = Field(default=None, gt=0)
    edited: bool = False


async def bind_account(database, settings, instance_id, platform: Platform, external_account_id):
    try:
        async with database.transaction() as connection:
            await connection.execute("SELECT pg_advisory_xact_lock_shared(744931602)")
            instance = await (
                await connection.execute(
                    "SELECT a.id FROM hangar.agent_instance a "
                    "JOIN hangar.node n ON n.id=a.node_id "
                    "WHERE a.id=%s AND a.node_id=%s AND a.cluster_id=%s "
                    "AND a.base_group_id IN (1,2) AND a.ended_at IS NULL "
                    "AND n.deleted_at IS NULL AND NOT n.spawning_fenced FOR UPDATE OF a",
                    (instance_id, settings.node_id, settings.cluster_id),
                )
            ).fetchone()
            if not instance:
                raise ApiError(
                    409, "chat_instance_unavailable", "Select a live local Administrator"
                )
            account = await (
                await connection.execute(
                    "SELECT a.* FROM hangar.chat_account a JOIN hangar.chat_platform p "
                    "ON p.id=a.platform_id WHERE a.instance_id=%s AND p.code=%s",
                    (instance_id, platform),
                )
            ).fetchone()
            if account:
                if account["external_account_id"] != external_account_id:
                    raise ApiError(
                        409, "chat_account_conflict", "This agent already owns an account"
                    )
                return account["id"]
            account = await (
                await connection.execute(
                    "INSERT INTO hangar.chat_account (instance_id,platform_id,external_account_id) "
                    "VALUES (%s,(SELECT id FROM hangar.chat_platform WHERE code=%s),%s) "
                    "RETURNING id",
                    (instance_id, platform, external_account_id),
                )
            ).fetchone()
            return account["id"]
    except UniqueViolation as error:
        raise ApiError(
            409, "chat_account_in_use", "Every agent needs its own chat account"
        ) from error


async def receive(database, settings, message: Incoming):
    if message.edited or (not message.text and not message.attachments):
        return None
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock_shared(744931602)")
        account = await (
            await connection.execute(
                "SELECT a.*,p.code AS platform FROM hangar.chat_account a "
                "JOIN hangar.chat_platform p ON p.id=a.platform_id "
                "JOIN hangar.agent_instance i ON i.id=a.instance_id "
                "JOIN hangar.node n ON n.id=i.node_id "
                "WHERE a.id=%s AND i.node_id=%s AND i.cluster_id=%s "
                "AND i.ended_at IS NULL AND n.deleted_at IS NULL "
                "AND NOT n.spawning_fenced FOR UPDATE OF i",
                (message.account_id, settings.node_id, settings.cluster_id),
            )
        ).fetchone()
        if not account:
            raise ApiError(409, "chat_account_unavailable", "The receiving account is unavailable")
        if settings.commander_handles.get(account["platform"]) != message.sender_handle:
            return None
        if not message.is_dm and message.mentioned_account_id != account["external_account_id"]:
            return None
        previous = await (
            await connection.execute(
                "SELECT id,arrival_sequence FROM hangar.inbound_message "
                "WHERE account_id=%s AND dm_id=%s AND platform_message_id=%s",
                (message.account_id, message.dm_id, message.message_id),
            )
        ).fetchone()
        if previous:
            return previous
        await connection.execute(
            "INSERT INTO hangar.chat_inbox (instance_id) VALUES (%s) "
            "ON CONFLICT (instance_id) DO NOTHING",
            (account["instance_id"],),
        )
        head = await (
            await connection.execute(
                "UPDATE hangar.chat_inbox SET latest_sequence=latest_sequence+1,"
                "updated_at=clock_timestamp() WHERE instance_id=%s RETURNING latest_sequence",
                (account["instance_id"],),
            )
        ).fetchone()
        original = await (
            await connection.execute(
                "INSERT INTO hangar.inbound_message "
                "(instance_id,account_id,platform_message_id,dm_id,"
                "is_dm,topic_id,sender_handle,text,arrival_sequence) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,arrival_sequence",
                (
                    account["instance_id"],
                    message.account_id,
                    message.message_id,
                    message.dm_id,
                    message.is_dm,
                    message.topic_id,
                    message.sender_handle,
                    message.text,
                    head["latest_sequence"],
                ),
            )
        ).fetchone()
        for position, file in enumerate(message.attachments):
            await connection.execute(
                "INSERT INTO hangar.inbound_attachment (message_id,position,filename,remote_id) "
                "VALUES (%s,%s,%s,%s)",
                (original["id"], position, file.filename, file.remote_id),
            )
        await connection.execute(
            "INSERT INTO hangar.inbound_delivery (message_id,state_id) VALUES (%s,%s)",
            (original["id"], 1 if message.attachments else 2),
        )
        return original


async def next_ready(connection, instance_id):
    message = await (
        await connection.execute(
            "SELECT m.*,d.state_id FROM hangar.inbound_message m "
            "JOIN hangar.inbound_delivery d ON d.message_id=m.id "
            "WHERE m.instance_id=%s AND d.state_id<>3 ORDER BY m.arrival_sequence LIMIT 1",
            (instance_id,),
        )
    ).fetchone()
    if not message or message["state_id"] != 2:
        return None
    attachments = await (
        await connection.execute(
            "SELECT f.hash,a.filename FROM hangar.inbound_attachment a "
            "JOIN hangar.file_in_inbound_attachment f ON f.inbound_attachment_id=a.id "
            "WHERE a.message_id=%s ORDER BY a.position",
            (message["id"],),
        )
    ).fetchall()
    return {**message, "attachments": [dict(row) for row in attachments]}


async def store_attachment(database, files, message_id, position, attachment: Attachment):
    async with database.transaction() as connection:
        original = await (
            await connection.execute(
                "SELECT id,filename FROM hangar.inbound_attachment "
                "WHERE message_id=%s AND position=%s",
                (message_id, position),
            )
        ).fetchone()
    if not original or original["filename"] != attachment.filename:
        raise ApiError(409, "attachment_mismatch", "Stored file must match the original attachment")
    # Verify actual bytes through File Store before any message can become ready.
    await files.materialize([attachment])
    async with database.transaction() as connection:
        await connection.execute(
            "SELECT id FROM hangar.inbound_delivery WHERE message_id=%s FOR UPDATE",
            (message_id,),
        )
        await connection.execute(
            "INSERT INTO hangar.file_in_inbound_attachment (inbound_attachment_id,hash) "
            "VALUES (%s,%s) ON CONFLICT (inbound_attachment_id) DO NOTHING",
            (original["id"], attachment.hash),
        )
        saved = await (
            await connection.execute(
                "SELECT hash FROM hangar.file_in_inbound_attachment WHERE inbound_attachment_id=%s",
                (original["id"],),
            )
        ).fetchone()
        if saved["hash"] != attachment.hash:
            raise ApiError(
                409, "attachment_mismatch", "The original attachment already has its bytes"
            )
        await connection.execute(
            "UPDATE hangar.inbound_delivery SET state_id=2,error_code=NULL,"
            "updated_at=clock_timestamp() WHERE message_id=%s AND state_id IN (1,4) "
            "AND NOT EXISTS (SELECT 1 FROM hangar.inbound_attachment a "
            "LEFT JOIN hangar.file_in_inbound_attachment f ON f.inbound_attachment_id=a.id "
            "WHERE a.message_id=%s AND f.id IS NULL)",
            (message_id, message_id),
        )


async def destination(connection, instance_id, *, source_message_id=None):
    row = await (
        await connection.execute(
            "SELECT m.id AS source_message_id,m.dm_id,m.topic_id,a.id AS account_id,"
            "a.external_account_id,p.code AS platform FROM hangar.inbound_message m "
            "JOIN hangar.chat_account a ON a.id=m.account_id "
            "JOIN hangar.chat_platform p ON p.id=a.platform_id "
            "WHERE m.instance_id=%s AND ((%s::uuid IS NULL AND m.is_dm) OR m.id=%s) "
            "ORDER BY m.arrival_sequence DESC LIMIT 1",
            (instance_id, source_message_id, source_message_id),
        )
    ).fetchone()
    if row is None:
        raise ApiError(409, "no_chat_destination", "This agent has no matching Commander DM")
    return dict(row)
