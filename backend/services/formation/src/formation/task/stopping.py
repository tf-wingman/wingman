"""A task-wide stop holds every role and keeps its original twelve-hour cutoff."""

from psycopg.types.json import Jsonb
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Stop

from formation.task.control import TaskCommand, require_actor


async def result(connection, stop_id):
    row = await (
        await connection.execute(
            "SELECT s.*,p.code AS prior_phase FROM formation.task_stop s "
            "JOIN formation.task_status p ON p.id=s.prior_status_id WHERE s.id=%s",
            (stop_id,),
        )
    ).fetchone()
    return {
        "task_id": str(row["task_id"]),
        "entry_id": str(row["entry_id"]),
        "status": "stopped_by_user",
        "prior_phase": row["prior_phase"],
        "requested_at": row["requested_at"].isoformat(),
        "stopped_at": row["stopped_at"].isoformat() if row["stopped_at"] else None,
        "cutoff_at": row["cutoff_at"].isoformat(),
        "dispatch_id": str(row["prior_dispatch_id"]) if row["prior_dispatch_id"] else None,
    }


async def stop(database, task_id, request: TaskCommand, key):
    receipt = Receipt(
        database,
        request.actor,
        "stop_task",
        key,
        {
            "task_id": str(task_id),
            "body": request.model_dump(mode="json"),
        },
    )
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        task = await (
            await connection.execute(
                "SELECT t.*,p.project_manager_id FROM formation.task t "
                "JOIN formation.project p ON p.id=t.project_id WHERE t.id=%s FOR UPDATE OF t",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        await require_actor(connection, request.actor, task["project_manager_id"])
        if task["status_id"] in (9, 10, 11, 13):
            raise ApiError(409, "task_terminal", "A terminal Task cannot be stopped or resumed")
        if task["status_id"] == 12:
            body = await result(connection, task["current_stop_id"])
            await receipt.finish(connection, 201, body)
            return 201, body
        stop_id = await establish_stop(connection, task, request.actor, request.reason)
        body = await result(connection, stop_id)
        await receipt.finish(connection, 201, body)
        return 201, body


async def establish_stop(connection, task, actor, reason, *, terminal=False):
    task_id = task["id"]
    previous = await (
        await connection.execute(
            "SELECT * FROM formation.dispatch WHERE id=%s FOR UPDATE",
            (task["active_dispatch_id"],),
        )
    ).fetchone()
    event = await (
        await connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,"
            "from_status_id,to_status_id,payload) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,at",
            (
                task_id,
                task["latest_sequence"] + 1,
                19 if terminal else 17,
                {"commander": 1, "agent": 2, "system": 3}[actor.kind],
                actor.id,
                task["status_id"],
                13 if terminal else 12,
                Jsonb({"comment": reason, "attachments": []}),
            ),
        )
    ).fetchone()
    stop_id = (await (await connection.execute("SELECT uuidv7() AS id")).fetchone())["id"]
    prevented = (
        not previous
        or previous["state_id"] in (6, 7)
        or (previous["state_id"] == 1 and previous["first_sent_at"] is None)
    )
    frame = (
        None
        if prevented
        else Stop(
            type="stop",
            stop_id=stop_id,
            task_id=task_id,
            agent_id=previous["agent_id"],
            source_entry_id=event["id"],
            target_start_dispatch_id=previous["id"],
            reason=reason,
        ).model_dump(mode="json")
    )
    await connection.execute(
        "INSERT INTO formation.task_stop "
        "(id,task_id,entry_id,prior_status_id,prior_dispatch_id,agent_id,node_id,body,"
        "state_id,requested_at,cutoff_at,stopped_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::timestamptz+interval '12 hours',%s)",
        (
            stop_id,
            task_id,
            event["id"],
            task["status_id"],
            previous["id"] if previous else None,
            previous["agent_id"] if previous else None,
            previous["node_id"] if previous else None,
            Jsonb(frame) if frame else None,
            2 if prevented else 1,
            event["at"],
            event["at"],
            event["at"] if prevented else None,
        ),
    )
    await connection.execute(
        "UPDATE formation.dispatch SET state_id=7,updated_at=clock_timestamp() "
        "WHERE task_id=%s AND state_id IN (1,2,3,5) "
        "AND (state_id<>3 OR %s) "
        "AND (id<>%s::uuid OR %s)",
        (task_id, terminal, task["active_dispatch_id"], prevented or terminal),
    )
    await connection.execute(
        "UPDATE formation.task SET status_id=%s,current_stop_id=%s,latest_sequence=%s,"
        "active_dispatch_id=%s,updated_at=clock_timestamp() WHERE id=%s",
        (
            13 if terminal else 12,
            stop_id,
            task["latest_sequence"] + 1,
            None if prevented or terminal else task["active_dispatch_id"],
            task_id,
        ),
    )
    return stop_id


async def expire(database, *, at=None):
    async with database.transaction() as connection:
        rows = await (
            await connection.execute(
                "SELECT t.*,s.entry_id FROM formation.task t JOIN formation.task_stop s "
                "ON s.id=t.current_stop_id WHERE t.status_id=12 "
                "AND s.cutoff_at<=COALESCE(%s::timestamptz,clock_timestamp()) "
                "ORDER BY s.cutoff_at,s.id LIMIT 100 FOR UPDATE OF t SKIP LOCKED",
                (at,),
            )
        ).fetchall()
        for task in rows:
            await connection.execute(
                "INSERT INTO formation.task_entry "
                "(task_id,sequence,kind_id,actor_kind_id,from_status_id,"
                "to_status_id,payload,links,at) "
                "VALUES (%s,%s,19,3,12,13,%s,%s,COALESCE(%s::timestamptz,clock_timestamp()))",
                (
                    task["id"],
                    task["latest_sequence"] + 1,
                    Jsonb(
                        {
                            "comment": "The current task-wide stop reached its 12-hour cutoff.",
                            "attachments": [],
                        }
                    ),
                    Jsonb({"interruption_entry_id": str(task["entry_id"])}),
                    at,
                ),
            )
            await connection.execute(
                "UPDATE formation.dispatch SET state_id=7,updated_at=clock_timestamp() "
                "WHERE task_id=%s AND state_id IN (1,2,3,5)",
                (task["id"],),
            )
            await connection.execute(
                "UPDATE formation.task SET status_id=13,latest_sequence=latest_sequence+1,"
                "active_dispatch_id=NULL,updated_at=clock_timestamp() WHERE id=%s",
                (task["id"],),
            )
        return [task["id"] for task in rows]
