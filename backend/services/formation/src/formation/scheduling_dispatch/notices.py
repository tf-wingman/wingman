"""Ordered follower delivery shares runtime registration, without changing Task state."""

from wingman_wire.errors import ApiError

from formation.project.record import MEMBERSHIP_LOCK


async def ready(database, peers):
    if not peers:
        return []
    outgoing = []
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        rows = await (
            await connection.execute(
                "SELECT d.*,r.generation FROM formation.task_notice d "
                "JOIN formation.runtime_node r ON r.node_id=d.node_id "
                "JOIN formation.registered_instance a ON a.agent_id=d.agent_id "
                "AND a.generation=r.generation AND a.registration_id=r.registration_id "
                "JOIN hangar.formation_node n ON n.id=d.node_id "
                "WHERE d.node_id=ANY(%s) AND d.state_id IN (1,2) "
                "AND r.disconnected_at IS NULL AND r.registration_id IS NOT NULL "
                "AND a.deleted_at IS NULL AND a.thread_state='available' "
                "AND n.deleted_at IS NULL AND NOT n.spawning_fenced "
                "AND NOT EXISTS (SELECT 1 FROM formation.retirement_fence f "
                "WHERE f.node_id=d.node_id AND f.state_id=1) "
                "AND (d.last_sent_at IS NULL OR "
                "d.last_sent_at<clock_timestamp()-interval '2 seconds') "
                "AND NOT EXISTS (SELECT 1 FROM formation.task_notice earlier "
                "WHERE earlier.agent_id=d.agent_id AND earlier.task_id=d.task_id "
                "AND earlier.state_id IN (1,2,3,5) "
                "AND earlier.source_sequence<d.source_sequence) "
                "ORDER BY d.created_at,d.id LIMIT 100 FOR UPDATE OF d SKIP LOCKED",
                (list(peers),),
            )
        ).fetchall()
        for row in rows:
            if peers.get(row["node_id"]) != row["generation"]:
                continue
            await connection.execute(
                "UPDATE formation.task_notice SET "
                "first_sent_at=COALESCE(first_sent_at,clock_timestamp()),"
                "last_sent_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=%s",
                (row["id"],),
            )
            outgoing.append((row["node_id"], row["generation"], row["body"]))
    return outgoing


async def delivery(connection, node_id, report):
    row = await (
        await connection.execute(
            "SELECT * FROM formation.task_notice WHERE id=%s FOR UPDATE",
            (report.dispatch_id,),
        )
    ).fetchone()
    if not row:
        return False
    if row["node_id"] != node_id or row["agent_id"] != report.agent_id:
        raise ApiError(409, "notice_target_mismatch", "Delivery does not match the hosted notice")
    state = {"accepted": 2, "started": 3, "delivered": 4, "uncertain": 5, "rejected": 6}[
        report.state
    ]
    if row["state_id"] in (4, 6, 7) or (row["state_id"] in (3, 5) and state == 2):
        return True
    await connection.execute(
        "UPDATE formation.task_notice SET state_id=%s,"
        "conversation_entry_id=COALESCE(conversation_entry_id,%s),"
        "provider_turn_ref=COALESCE(provider_turn_ref,%s),reason=%s,"
        "updated_at=clock_timestamp() WHERE id=%s",
        (state, report.conversation_entry_id, report.provider_turn_ref, report.reason, row["id"]),
    )
    return True
