"""Durable native evidence becomes a replayable delivery report without another prompt send."""

from wingman_wire.protocol import Delivery

STATE = {1: "accepted", 2: "started", 3: "delivered", 4: "uncertain", 5: "rejected"}


async def refresh(database, node_id):
    reports = []
    async with database.transaction() as connection:
        await connection.execute(
            "UPDATE hangar.task_delivery d SET resolved_at=clock_timestamp(),"
            "updated_at=clock_timestamp() FROM formation.follower_notice f "
            "WHERE d.dispatch_id=f.id AND d.node_id=%s AND d.operation='notice' "
            "AND d.resolved_at IS NULL AND f.state_id IN (4,6,7) AND d.state_id IN (3,5)",
            (node_id,),
        )
        rows = await (
            await connection.execute(
                "SELECT d.*,t.attempted_at AS turn_attempted_at,t.started_at AS turn_started_at,"
                "t.state_id AS turn_state,t.completed_at,t.error_code,"
                "t.provider_turn_ref AS native_turn "
                "FROM hangar.task_delivery d JOIN hangar.thread_turn t "
                "ON t.request_id=d.dispatch_id "
                "WHERE d.node_id=%s AND d.resolved_at IS NULL "
                "AND d.operation IN ('start','resume','notice') "
                "ORDER BY d.created_at,d.id FOR UPDATE OF d",
                (node_id,),
            )
        ).fetchall()
        for row in rows:
            if row["turn_state"] == 5:
                state = 5
            elif row["operation"] == "notice" and row["turn_state"] == 4:
                state = 4
            elif row["operation"] == "notice" and row["turn_state"] == 3:
                state = 3
            elif row["turn_started_at"] is not None:
                state = 2
            elif row["turn_state"] == 4:
                state = 4
            else:
                state = 1
            attempted = row["attempted_at"] or row["turn_attempted_at"]
            confirmed = row["confirmed_at"] or row["turn_started_at"]
            provider = row["provider_turn_ref"] or row["native_turn"]
            reason = row["error_code"] if state in (4, 5) else row["reason"]
            previous = (
                row["state_id"],
                row["attempted_at"],
                row["confirmed_at"],
                row["provider_turn_ref"],
                row["reason"],
            )
            current = (state, attempted, confirmed, provider, reason)
            if previous != current:
                update = await (
                    await connection.execute(
                        "UPDATE hangar.task_delivery SET "
                        "state_id=%s,attempted_at=%s,confirmed_at=%s,"
                        "provider_turn_ref=%s,reason=%s,updated_at=clock_timestamp() WHERE id=%s "
                        "RETURNING updated_at",
                        (*current, row["id"]),
                    )
                ).fetchone()
                row["updated_at"] = update["updated_at"]
            reports.append(
                Delivery(
                    type="delivery",
                    dispatch_id=row["dispatch_id"],
                    agent_id=row["instance_id"],
                    state=STATE[state],
                    observed_at=confirmed or row["updated_at"],
                    conversation_entry_id=row["input_entry_id"],
                    provider_turn_ref=provider,
                    reason=reason,
                )
            )
    return reports
