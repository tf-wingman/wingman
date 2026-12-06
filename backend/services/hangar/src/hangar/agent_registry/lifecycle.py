"""Registry outcomes follow confirmed provider evidence, independently of Task history."""

from wingman_wire.errors import ApiError
from wingman_wire.locking import worker_binding_lock

from hangar.conversation.record import EntryDraft, append


async def record_thread_loss(connection, instance_id, node_id):
    await connection.execute(
        "SELECT pg_advisory_xact_lock(%s)", (worker_binding_lock(instance_id),)
    )
    row = await (
        await connection.execute(
            "SELECT a.id,a.ended_at,b.id AS binding_id,v.id AS conversation_id "
            "FROM hangar.agent_instance a JOIN hangar.thread_binding b ON b.instance_id=a.id "
            "JOIN hangar.conversation v ON v.instance_id=a.id "
            "WHERE a.id=%s AND a.node_id=%s FOR UPDATE OF a",
            (instance_id, node_id),
        )
    ).fetchone()
    if row is None:
        raise ApiError(409, "thread_not_bound", "No local thread binding matches the loss report")
    event = await (
        await connection.execute(
            "INSERT INTO hangar.thread_loss (thread_binding_id,reason) "
            "VALUES (%s,'provider_confirmed') "
            "ON CONFLICT (thread_binding_id) DO NOTHING RETURNING id",
            (row["binding_id"],),
        )
    ).fetchone()
    if event is None:
        event = await (
            await connection.execute(
                "SELECT id FROM hangar.thread_loss WHERE thread_binding_id=%s", (row["binding_id"],)
            )
        ).fetchone()
        return event["id"]
    if row["ended_at"] is None:
        await connection.execute(
            "UPDATE hangar.agent_instance SET status_id=6,ended_at=clock_timestamp(),"
            "end_reason='thread_lost',observed_at=clock_timestamp(),updated_at=clock_timestamp(),"
            "revision=revision+1 WHERE id=%s",
            (instance_id,),
        )
        await append(
            connection,
            row["conversation_id"],
            EntryDraft(
                kind="error",
                actor={"kind": "system"},
                text="The coding tool confirmed permanent loss of this instance's thread.",
                attachments=[],
            ),
        )
    return event["id"]
