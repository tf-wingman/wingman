"""Reserve admission before sending; replay an exact committed dispatch after a disconnect."""

from formation.project.record import MEMBERSHIP_LOCK

ADMISSION_LOCK = 744931603


async def ready(database, peers, concurrency):
    if not peers:
        return []
    outgoing = []
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (ADMISSION_LOCK,))
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        count = await (
            await connection.execute(
                "SELECT count(*) AS n FROM (SELECT d.id FROM formation.dispatch d "
                "JOIN formation.task t ON t.active_dispatch_id=d.id "
                "WHERE d.first_sent_at IS NOT NULL AND d.state_id IN (1,2,3,5) "
                "AND t.status_id NOT IN (9,10,11,13) "
                "UNION SELECT prior_dispatch_id FROM formation.task_stop "
                "WHERE state_id<>2 AND body IS NOT NULL) admitted"
            )
        ).fetchone()
        available = max(0, concurrency - count["n"])
        rows = await (
            await connection.execute(
                "SELECT d.*,r.generation FROM formation.dispatch d "
                "JOIN formation.task t ON t.active_dispatch_id=d.id "
                "JOIN formation.runtime_node r ON r.node_id=d.node_id "
                "JOIN formation.registered_instance a ON a.agent_id=d.agent_id "
                "AND a.generation=r.generation AND a.registration_id=r.registration_id "
                "JOIN hangar.formation_node n ON n.id=d.node_id "
                "WHERE d.node_id=ANY(%s) AND d.state_id IN (1,2) "
                "AND (t.status_id IN (1,3,5,7,8) OR "
                "(t.status_id IN (2,4,6) AND d.body->>'operation'='resume')) "
                "AND r.disconnected_at IS NULL AND r.registration_id IS NOT NULL "
                "AND a.deleted_at IS NULL AND a.thread_state='available' "
                "AND n.deleted_at IS NULL AND NOT n.spawning_fenced "
                "AND NOT EXISTS (SELECT 1 FROM formation.retirement_fence f "
                "WHERE f.node_id=d.node_id AND f.state_id=1) "
                "AND (d.last_sent_at IS NULL OR "
                "d.last_sent_at<clock_timestamp()-interval '2 seconds') "
                "ORDER BY (d.first_sent_at IS NULL),d.created_at,d.id LIMIT 100 FOR UPDATE OF t,d",
                (list(peers),),
            )
        ).fetchall()
        for row in rows:
            if peers.get(row["node_id"]) != row["generation"]:
                continue
            if row["first_sent_at"] is None:
                if available == 0:
                    continue
                available -= 1
            await connection.execute(
                "UPDATE formation.dispatch SET "
                "first_sent_at=COALESCE(first_sent_at,clock_timestamp()),"
                "last_sent_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=%s",
                (row["id"],),
            )
            outgoing.append((row["node_id"], row["generation"], row["body"]))
    return outgoing
