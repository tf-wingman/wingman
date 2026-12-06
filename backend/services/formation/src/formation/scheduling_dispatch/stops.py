"""Stop control bypasses new-turn capacity and replays until execution is confirmed stopped."""

from wingman_wire.errors import ApiError

from formation.task.replacement import activate


async def ready(database, peers):
    if not peers:
        return []
    outgoing = []
    async with database.transaction() as connection:
        rows = await (
            await connection.execute(
                "SELECT s.*,r.generation FROM formation.task_stop s "
                "JOIN formation.runtime_node r ON r.node_id=s.node_id "
                "WHERE s.node_id=ANY(%s) AND s.body IS NOT NULL AND s.state_id<>2 "
                "AND r.disconnected_at IS NULL AND r.registration_id IS NOT NULL "
                "AND (s.last_sent_at IS NULL OR "
                "s.last_sent_at<clock_timestamp()-interval '2 seconds') "
                "ORDER BY s.requested_at,s.id LIMIT 100 FOR UPDATE OF s SKIP LOCKED",
                (list(peers),),
            )
        ).fetchall()
        for row in rows:
            if peers.get(row["node_id"]) != row["generation"]:
                continue
            await connection.execute(
                "UPDATE formation.task_stop SET "
                "first_sent_at=COALESCE(first_sent_at,clock_timestamp()),"
                "last_sent_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=%s",
                (row["id"],),
            )
            outgoing.append((row["node_id"], row["generation"], row["body"]))
    return outgoing


async def stopped(database, node_id, report, generation=None):
    async with database.transaction() as connection:
        if generation is not None:
            runtime = await (
                await connection.execute(
                    "SELECT generation,registration_id,disconnected_at FROM formation.runtime_node "
                    "WHERE node_id=%s FOR SHARE",
                    (node_id,),
                )
            ).fetchone()
            if (
                not runtime
                or runtime["generation"] != generation
                or runtime["registration_id"] is None
                or runtime["disconnected_at"]
            ):
                raise ApiError(409, "connection_replaced", "Stop connection is no longer current")
        row = await (
            await connection.execute(
                "SELECT s.* FROM formation.task_stop s JOIN formation.task t ON t.id=s.task_id "
                "WHERE s.id=%s AND s.node_id=%s AND s.agent_id=%s AND s.prior_dispatch_id=%s "
                "FOR UPDATE OF t,s",
                (report.stop_id, node_id, report.agent_id, report.target_start_dispatch_id),
            )
        ).fetchone()
        if not row:
            raise ApiError(
                409, "stop_target_mismatch", "Confirmation does not match its stop request"
            )
        if row["state_id"] == 2:
            return
        confirmed = report.state == "confirmed"
        await connection.execute(
            "UPDATE formation.task_stop SET state_id=%s,stopped_at=%s,"
            "updated_at=clock_timestamp() WHERE id=%s",
            (2 if confirmed else 3, report.observed_at if confirmed else None, row["id"]),
        )
        if confirmed:
            await connection.execute(
                "UPDATE formation.dispatch SET state_id=7,updated_at=clock_timestamp() WHERE id=%s",
                (row["prior_dispatch_id"],),
            )
            await connection.execute(
                "UPDATE formation.task SET active_dispatch_id=NULL,updated_at=clock_timestamp() "
                "WHERE id=%s AND active_dispatch_id=%s",
                (row["task_id"], row["prior_dispatch_id"]),
            )
            await activate(connection, row["task_id"])
