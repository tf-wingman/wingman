"""Only persisted connector start evidence advances a Task into its working phase."""

from psycopg.types.json import Jsonb
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Delivery

from formation.scheduling_dispatch import notices, updates
from formation.task.lifecycle import WORKING_STATUS


async def delivery(database, node_id, report: Delivery, generation=None):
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
                raise ApiError(
                    409, "connection_replaced", "Delivery connection is no longer current"
                )
        if await notices.delivery(connection, node_id, report):
            return
        row = await (
            await connection.execute(
                "SELECT d.*,t.status_id AS task_status,t.active_dispatch_id,t.latest_sequence,"
                "t.paused_status_id "
                "FROM formation.dispatch d JOIN formation.task t ON t.id=d.task_id "
                "WHERE d.id=%s AND d.node_id=%s AND d.agent_id=%s FOR UPDATE OF t,d",
                (report.dispatch_id, node_id, report.agent_id),
            )
        ).fetchone()
        if not row:
            raise ApiError(
                409, "dispatch_target_mismatch", "Delivery does not match the hosted dispatch"
            )
        if row["state_id"] == 7:
            return  # A stop fence cannot be undone by a late acceptance or start report.
        if row["operation"] == "update":
            await updates.delivery(connection, row, report)
            return
        state = report.state
        if state == "delivered":
            raise ApiError(
                409, "invalid_delivery_state", "A turn start must be confirmed as started"
            )
        if row["state_id"] == 3:
            # A later acceptance or uncertain report cannot replace start evidence.
            if state == "started":
                await connection.execute(
                    "UPDATE formation.dispatch SET "
                    "provider_turn_ref=COALESCE(provider_turn_ref,%s),"
                    "conversation_entry_id=COALESCE(conversation_entry_id,%s),"
                    "updated_at=clock_timestamp() WHERE id=%s AND "
                    "((provider_turn_ref IS NULL AND %s::text IS NOT NULL) OR "
                    "(conversation_entry_id IS NULL AND %s::uuid IS NOT NULL))",
                    (
                        report.provider_turn_ref,
                        report.conversation_entry_id,
                        report.dispatch_id,
                        report.provider_turn_ref,
                        report.conversation_entry_id,
                    ),
                )
            return
        state_id = {"accepted": 2, "started": 3, "uncertain": 5, "rejected": 6}[state]
        if row["state_id"] in (5, 6) and state == "accepted":
            return
        await connection.execute(
            "UPDATE formation.dispatch SET state_id=%s,"
            "accepted_at=CASE WHEN %s IN ('accepted','started') "
            "THEN COALESCE(accepted_at,clock_timestamp()) ELSE accepted_at END,"
            "started_at=CASE WHEN %s='started' "
            "THEN COALESCE(started_at,clock_timestamp()) ELSE started_at END,"
            "conversation_entry_id=COALESCE(conversation_entry_id,%s),"
            "provider_turn_ref=COALESCE(provider_turn_ref,%s),reason=%s,"
            "updated_at=clock_timestamp() "
            "WHERE id=%s",
            (
                state_id,
                state,
                state,
                report.conversation_entry_id,
                report.provider_turn_ref,
                report.reason,
                report.dispatch_id,
            ),
        )
        if state != "started" or row["active_dispatch_id"] != report.dispatch_id:
            return
        eligible = {1: {1}, 2: {3, 7}, 3: {5}}
        role = {1: "assignee", 2: "tester", 3: "fixer"}[row["role_id"]]
        next_status = WORKING_STATUS[role]
        if row["body"]["operation"] == "resume":
            if row["task_status"] != next_status and not (
                row["task_status"] == 8 and row["paused_status_id"] == next_status
            ):
                return
        elif row["task_status"] not in eligible[row["role_id"]]:
            return
        sequence = row["latest_sequence"] + 1
        await connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,role_id,from_status_id,to_status_id,"
            "start_dispatch_id,payload) "
            "VALUES (%s,%s,2,2,%s,%s,%s,%s,%s,%s)",
            (
                row["task_id"],
                sequence,
                report.agent_id,
                row["role_id"],
                row["task_status"],
                next_status,
                report.dispatch_id,
                Jsonb({"comment": f"The {role.title()} started this turn.", "attachments": []}),
            ),
        )
        await connection.execute(
            "UPDATE formation.task SET status_id=%s,latest_sequence=%s,"
            "pause_entry_id=NULL,paused_status_id=NULL,"
            "updated_at=clock_timestamp() WHERE id=%s",
            (next_status, sequence, row["task_id"]),
        )
