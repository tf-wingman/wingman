"""Deliver ordered input and continue a turn that finished before receiving it."""

from psycopg.types.json import Jsonb
from wingman_wire.errors import ApiError
from wingman_wire.models import TaskPayload
from wingman_wire.protocol import Dispatch

from formation.project.record import MEMBERSHIP_LOCK
from formation.task.handoff import continue_turn


async def ready(database, peers):
    if not peers:
        return []
    outgoing = []
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        rows = await (
            await connection.execute(
                "SELECT d.*,r.generation FROM formation.dispatch d "
                "JOIN formation.task t ON t.active_dispatch_id=d.target_start_dispatch_id "
                "JOIN formation.dispatch p ON p.id=d.target_start_dispatch_id "
                "JOIN formation.task_entry e ON e.id=d.source_entry_id "
                "JOIN formation.runtime_node r ON r.node_id=d.node_id "
                "JOIN hangar.formation_node n ON n.id=d.node_id "
                "WHERE d.node_id=ANY(%s) AND d.operation='update' "
                "AND d.state_id IN (1,2) AND p.state_id=3 AND t.status_id IN (2,4,6) "
                "AND r.disconnected_at IS NULL AND r.registration_id IS NOT NULL "
                "AND n.deleted_at IS NULL AND NOT n.spawning_fenced "
                "AND NOT EXISTS (SELECT 1 FROM formation.retirement_fence f "
                "WHERE f.node_id=d.node_id AND f.state_id=1) "
                "AND (d.last_sent_at IS NULL OR "
                "d.last_sent_at<clock_timestamp()-interval '2 seconds') "
                "AND NOT EXISTS (SELECT 1 FROM formation.dispatch earlier "
                "JOIN formation.task_entry be ON be.id=earlier.source_entry_id "
                "WHERE earlier.operation='update' "
                "AND earlier.target_start_dispatch_id=d.target_start_dispatch_id "
                "AND earlier.state_id NOT IN (4,7) AND be.sequence<e.sequence) "
                "ORDER BY e.at,d.task_id,e.sequence LIMIT 100 FOR UPDATE OF d SKIP LOCKED",
                (list(peers),),
            )
        ).fetchall()
        for row in rows:
            if peers.get(row["node_id"]) != row["generation"]:
                continue
            await connection.execute(
                "UPDATE formation.dispatch SET "
                "first_sent_at=COALESCE(first_sent_at,clock_timestamp()),"
                "last_sent_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=%s",
                (row["id"],),
            )
            outgoing.append((row["node_id"], row["generation"], row["body"]))
    return outgoing


async def delivery(connection, row, report):
    if report.state == "started":
        raise ApiError(409, "invalid_delivery_state", "An update does not start a worker turn")
    if row["state_id"] in (4, 6, 7):
        return
    if row["state_id"] == 5 and report.state == "accepted":
        return
    state_id = {"accepted": 2, "delivered": 4, "uncertain": 5, "rejected": 6}[report.state]
    await connection.execute(
        "UPDATE formation.dispatch SET state_id=%s,"
        "accepted_at=CASE WHEN %s IN (2,4) "
        "THEN COALESCE(accepted_at,clock_timestamp()) ELSE accepted_at END,"
        "conversation_entry_id=COALESCE(conversation_entry_id,%s),"
        "provider_turn_ref=COALESCE(provider_turn_ref,%s),reason=%s,"
        "updated_at=clock_timestamp() WHERE id=%s",
        (
            state_id,
            state_id,
            report.conversation_entry_id,
            report.provider_turn_ref,
            report.reason,
            row["id"],
        ),
    )
    if (
        report.state == "rejected"
        and report.reason == "target_finished"
        and row["active_dispatch_id"] == row["target_start_dispatch_id"]
        and row["task_status"] in (2, 4, 6)
    ):
        await catch_up(connection, row)


async def catch_up(connection, update):
    task = await (
        await connection.execute(
            "SELECT * FROM formation.task WHERE id=%s",
            (update["task_id"],),
        )
    ).fetchone()
    previous = await (
        await connection.execute(
            "SELECT body FROM formation.dispatch WHERE id=%s",
            (update["target_start_dispatch_id"],),
        )
    ).fetchone()
    previous = Dispatch.model_validate(previous["body"])
    sequence = task["latest_sequence"] + 1
    marker = await (
        await connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,role_id,"
            "from_status_id,to_status_id,payload,links) "
            "VALUES (%s,%s,14,3,%s,%s,%s,%s,%s) RETURNING id",
            (
                task["id"],
                sequence,
                update["role_id"],
                task["status_id"],
                task["status_id"],
                Jsonb(
                    {
                        "comment": "The previous turn finished before queued input "
                        "could be delivered. "
                        "The same worker continues this phase with the accepted updates.",
                        "attachments": [],
                    }
                ),
                Jsonb({"undelivered_entry_id": str(update["source_entry_id"])}),
            ),
        )
    ).fetchone()
    dispatch_id = await continue_turn(
        connection,
        previous,
        marker["id"],
        sequence,
        payload=TaskPayload.model_validate(task["effective_payload"])
        if previous.role == "assignee"
        else None,
    )
    await connection.execute(
        "UPDATE formation.dispatch SET state_id=7,updated_at=clock_timestamp() "
        "WHERE target_start_dispatch_id=%s AND state_id<>4",
        (update["target_start_dispatch_id"],),
    )
    await connection.execute(
        "UPDATE formation.task SET latest_sequence=%s,active_dispatch_id=%s,"
        "updated_at=clock_timestamp() WHERE id=%s",
        (sequence, dispatch_id, task["id"]),
    )
