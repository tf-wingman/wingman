"""Following is a durable subscription, independent of immutable worker assignments."""

from uuid import UUID

from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, WireModel

from formation.project.record import MEMBERSHIP_LOCK
from formation.scheduling_dispatch.retirement import require_unfenced
from formation.task.control import require_actor


class Follow(WireModel):
    actor: Actor


class Following(WireModel):
    task_id: UUID
    agent_id: UUID
    following: bool


async def set_following(database, task_id, agent_id, request, key, *, following):
    if request.actor.kind == "system":
        raise ApiError(422, "invalid_actor", "A Commander or agent manages following")
    receipt = Receipt(
        database,
        request.actor,
        "task_following",
        key,
        {"task_id": str(task_id), "agent_id": str(agent_id), "following": following},
    )
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        await connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (MEMBERSHIP_LOCK,))
        task = await (
            await connection.execute(
                "SELECT t.latest_sequence,p.project_manager_id "
                "FROM formation.task t JOIN formation.project p ON p.id=t.project_id "
                "WHERE t.id=%s FOR UPDATE OF t",
                (task_id,),
            )
        ).fetchone()
        if not task:
            raise ApiError(404, "unknown_task", "Task ID is unknown")
        await require_actor(connection, request.actor, task["project_manager_id"])
        if following:
            agent = await (
                await connection.execute(
                    "SELECT a.* FROM hangar.formation_instance a "
                    "JOIN hangar.formation_instance p ON p.id=%s "
                    "WHERE a.id=%s AND a.cluster_id=p.cluster_id",
                    (task["project_manager_id"], agent_id),
                )
            ).fetchone()
            if not agent or agent["ended_at"] or not agent["provider_thread_ref"]:
                raise ApiError(409, "invalid_follower", "Follow with a live agent in this cluster")
            if agent["spawning_fenced"] or agent["node_retired_at"]:
                raise ApiError(
                    409, "node_fenced", "The follower's node is unavailable for new work"
                )
            await require_unfenced(connection, agent["node_id"])
            if agent["base_group_id"] == 4:
                bound = await (
                    await connection.execute(
                        "SELECT id FROM formation.worker_binding WHERE task_id=%s AND agent_id=%s",
                        (task_id, agent_id),
                    )
                ).fetchone()
                if not bound:
                    raise ApiError(
                        409, "drone_task_mismatch", "A Drone follows only its lifetime Task"
                    )
            await connection.execute(
                "INSERT INTO formation.task_follower (task_id,agent_id,after_sequence) "
                "VALUES (%s,%s,%s) ON CONFLICT (task_id,agent_id) "
                "WHERE deleted_at IS NULL DO NOTHING",
                (task_id, agent_id, task["latest_sequence"]),
            )
        else:
            await connection.execute(
                "UPDATE formation.task_follower SET through_sequence=%s,"
                "deleted_at=clock_timestamp(),updated_at=clock_timestamp() "
                "WHERE task_id=%s AND agent_id=%s AND deleted_at IS NULL",
                (task["latest_sequence"], task_id, agent_id),
            )
        result = Following(task_id=task_id, agent_id=agent_id, following=following)
        body = result.model_dump(mode="json")
        await receipt.finish(connection, 200, body)
        return 200, body
