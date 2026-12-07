"""Agent-emitted chat text and files commit with their Conversation and outgoing intent."""

from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError

from hangar.agent_harness.turn import bound_instance
from hangar.chat_adapter.inspection import outbox
from hangar.chat_adapter.outgoing import enqueue
from hangar.conversation.record import EntryDraft, append
from hangar.task_delivery.files import AttachmentCache


async def publish(database, settings, request, key):
    receipt = Receipt(database, request.actor, "publish_chat", key, request.model_dump(mode="json"))
    async with database.transaction() as connection:
        replay = await receipt.lookup(connection)
        if replay:
            return replay
    # Verify every referenced file before publishing any part of the output.
    await AttachmentCache(settings).materialize(request.attachments)
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        await connection.execute("SELECT pg_advisory_xact_lock_shared(744931602)")
        instance = await bound_instance(connection, settings, request.instance_id)
        if not instance:
            raise ApiError(404, "unknown_instance", "Publish through the agent's hosting node")
        if instance["base_group_id"] not in (1, 2):
            raise ApiError(
                409, "chat_group_required", "Only Wingman and Coordinator send chat messages"
            )
        if (
            instance["status_id"] not in (2, 3)
            or instance["ended_at"]
            or instance["node_retired"]
            or instance["spawning_fenced"]
        ):
            raise ApiError(409, "instance_not_ready", "The instance cannot publish chat output")
        if request.source_message_id:
            source = await (
                await connection.execute(
                    "SELECT id FROM hangar.inbound_message WHERE id=%s AND instance_id=%s",
                    (request.source_message_id, request.instance_id),
                )
            ).fetchone()
            if not source:
                raise ApiError(
                    409, "chat_source_mismatch", "Reply to this agent's original message"
                )
        account = await (
            await connection.execute(
                "SELECT id FROM hangar.chat_account WHERE instance_id=%s LIMIT 1",
                (request.instance_id,),
            )
        ).fetchone()
        if not account:
            raise ApiError(409, "chat_account_unavailable", "This agent has no chat account")
        entry = await append(
            connection,
            instance["conversation_id"],
            EntryDraft(
                kind=request.kind,
                actor=request.actor,
                text=request.text,
                attachments=request.attachments,
                source_message_id=request.source_message_id,
            ),
        )
        message_id = await enqueue(connection, request.instance_id, entry["id"])
        body = (await outbox(connection, settings.cluster_id, {}, message_id=message_id))[0]
        await receipt.finish(connection, 201, body)
        return 201, body
