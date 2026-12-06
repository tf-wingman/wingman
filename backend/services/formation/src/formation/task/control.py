"""Task commands retain actor attribution within the single Commander's cluster."""

from pydantic import Field, model_validator
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, WireModel


class TaskCommand(WireModel):
    actor: Actor
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def explicit_actor(self):
        if self.actor.kind == "system" or not self.reason.strip():
            raise ValueError("A Task command requires a Commander or agent and a reason")
        return self


async def require_actor(connection, actor, manager_id):
    if actor.kind == "commander":
        return
    row = await (
        await connection.execute(
            "SELECT a.id FROM hangar.formation_instance a "
            "JOIN hangar.formation_instance p ON p.id=%s "
            "WHERE a.id=%s AND a.ended_at IS NULL AND a.cluster_id=p.cluster_id",
            (manager_id, actor.id),
        )
    ).fetchone()
    if not row:
        raise ApiError(409, "invalid_actor", "The acting agent belongs to this cluster")
