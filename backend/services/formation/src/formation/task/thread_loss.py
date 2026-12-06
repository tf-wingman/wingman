"""Cancel only when a permanently lost thread belongs to a role that can still act."""

from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, Field
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, WireModel
from wingman_wire.protocol import Role

from formation.task.cancellation import cancel_locked
from formation.task.models import TaskStatus


class ThreadLoss(WireModel):
    node_id: UUID
    agent_id: UUID
    thread_ref: str = Field(min_length=1)
    observed_at: AwareDatetime
    reason: str = Field(min_length=1)


class ReportedLoss(WireModel):
    agent_id: UUID
    task_id: UUID | None
    affected_roles: list[Role]
    status: TaskStatus | None
    entry_id: UUID | None


def remaining_roles(task):
    if task["status_id"] in (9, 10, 11, 13):
        return set()
    phase = task["stop_prior_status"] if task["status_id"] == 12 else task["status_id"]
    if phase == 8:
        phase = task["paused_status_id"]
    return {"assignee", "tester", "fixer"} if phase in (1, 2) else {"tester", "fixer"}


async def report(database, request: ThreadLoss, key):
    actor = Actor(kind="system")
    receipt = Receipt(database, actor, "report_thread_loss", key, request.model_dump(mode="json"))
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        agent = await (
            await connection.execute(
                "SELECT * FROM hangar.formation_instance WHERE id=%s",
                (request.agent_id,),
            )
        ).fetchone()
        if (
            not agent
            or agent["node_id"] != request.node_id
            or agent["provider_thread_ref"] != request.thread_ref
            or agent["ended_at"] is None
        ):
            raise ApiError(
                409,
                "thread_loss_unconfirmed",
                "Loss must match the ended instance's bound thread and node",
            )
        binding = await (
            await connection.execute(
                "SELECT task_id FROM formation.worker_binding WHERE agent_id=%s",
                (request.agent_id,),
            )
        ).fetchone()
        task, affected, entry_id = None, [], None
        if binding:
            task = await (
                await connection.execute(
                    "SELECT t.*,s.code AS status,u.prior_status_id AS stop_prior_status "
                    "FROM formation.task t JOIN formation.task_status s ON s.id=t.status_id "
                    "LEFT JOIN formation.task_stop u ON u.id=t.current_stop_id "
                    "WHERE t.id=%s FOR UPDATE OF t",
                    (binding["task_id"],),
                )
            ).fetchone()
            rows = await (
                await connection.execute(
                    "SELECT r.code FROM formation.task_role a "
                    "JOIN formation.worker_binding b ON b.id=a.worker_binding_id "
                    "JOIN formation.worker_role r ON r.id=a.role_id "
                    "WHERE b.agent_id=%s AND a.task_id=%s ORDER BY r.id",
                    (request.agent_id, task["id"]),
                )
            ).fetchall()
            remaining = remaining_roles(task)
            affected = [row["code"] for row in rows if row["code"] in remaining]
            if affected:
                reason = (
                    f"Permanent thread loss confirmed for {agent['label']} ({request.agent_id}); "
                    f"remaining role(s): {', '.join(affected)}. Task status: {task['status']}. "
                    f"Provider evidence: {request.reason}."
                )
                await connection.execute(
                    "INSERT INTO formation.task_entry "
                    "(task_id,sequence,kind_id,actor_kind_id,from_status_id,to_status_id,payload) "
                    "VALUES (%s,%s,11,3,%s,%s,%s)",
                    (
                        task["id"],
                        task["latest_sequence"] + 1,
                        task["status_id"],
                        task["status_id"],
                        Jsonb({"comment": reason, "attachments": []}),
                    ),
                )
                await connection.execute(
                    "UPDATE formation.task SET latest_sequence=latest_sequence+1 WHERE id=%s",
                    (task["id"],),
                )
                task["latest_sequence"] += 1
                cancelled = await cancel_locked(connection, task, actor, reason)
                entry_id = cancelled["entry_id"]
        body = ReportedLoss(
            agent_id=request.agent_id,
            task_id=task["id"] if task else None,
            affected_roles=affected,
            status="cancelled" if affected else task["status"] if task else None,
            entry_id=entry_id,
        ).model_dump(mode="json")
        await receipt.finish(connection, 201, body)
        return 201, body
