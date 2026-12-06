"""Explicit Commander cancellation closes every role while stop confirmation remains durable."""

from psycopg.types.json import Jsonb
from pydantic import model_validator
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError

from formation.task.control import TaskCommand
from formation.task.stopping import establish_stop, result


class Cancellation(TaskCommand):
    @model_validator(mode="after")
    def commander_only(self):
        if self.actor.kind != "commander":
            raise ValueError("Explicit cancellation belongs to the Commander")
        return self


async def cancel(database, task_id, request: Cancellation, key):
    receipt = Receipt(
        database,
        request.actor,
        "cancel_task",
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
                "SELECT * FROM formation.task WHERE id=%s FOR UPDATE",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        if task["status_id"] in (9, 10, 11, 13):
            raise ApiError(409, "task_terminal", "A terminal Task cannot change its outcome")
        body = await cancel_locked(connection, task, request.actor, request.reason)
        await receipt.finish(connection, 201, body)
        return 201, body


async def cancel_locked(connection, task, actor, reason):
    task_id = task["id"]
    if task["status_id"] == 12:
        stop_id = task["current_stop_id"]
        event = await (
            await connection.execute(
                "INSERT INTO formation.task_entry "
                "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,"
                "from_status_id,to_status_id,payload) "
                "VALUES (%s,%s,19,%s,%s,12,13,%s) RETURNING id,at",
                (
                    task_id,
                    task["latest_sequence"] + 1,
                    {"commander": 1, "agent": 2, "system": 3}[actor.kind],
                    actor.id,
                    Jsonb({"comment": reason, "attachments": []}),
                ),
            )
        ).fetchone()
        await connection.execute(
            "UPDATE formation.dispatch SET state_id=7,updated_at=clock_timestamp() "
            "WHERE task_id=%s AND state_id IN (1,2,3,5)",
            (task_id,),
        )
        await connection.execute(
            "UPDATE formation.task SET status_id=13,active_dispatch_id=NULL,"
            "latest_sequence=latest_sequence+1,updated_at=clock_timestamp() WHERE id=%s",
            (task_id,),
        )
    else:
        stop_id = await establish_stop(connection, task, actor, reason, terminal=True)
        event = await (
            await connection.execute(
                "SELECT e.id,e.at FROM formation.task_entry e "
                "JOIN formation.task_stop s ON s.entry_id=e.id WHERE s.id=%s",
                (stop_id,),
            )
        ).fetchone()
    body = await result(connection, stop_id)
    body.update(
        {
            "entry_id": str(event["id"]),
            "status": "cancelled",
            "requested_at": event["at"].isoformat(),
            "cutoff_at": None,
        }
    )
    return body
