"""Instance directory reads the exact definitions bound for the agent's lifetime."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from psycopg import sql
from pydantic import Field
from wingman_wire.errors import ApiError
from wingman_wire.models import Reference, WireModel

from hangar.agent_registry.builtins import BaseGroup

InstanceStatus = Literal["provisioning", "idle", "running", "paused", "uncertain", "ended"]


class InstanceQuery(WireModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None
    node_id: UUID | None = None
    group_id: UUID | None = None
    template_id: UUID | None = None
    status: InstanceStatus | None = None
    lifecycle: Literal["open", "ended"] | None = None


class BoundRevisions(WireModel):
    group: int
    template: int
    harness: int


class InstanceView(WireModel):
    id: UUID
    label: str
    node: Reference
    group: Reference
    template: Reference
    harness: Reference
    base_group: BaseGroup
    bound_revisions: BoundRevisions
    workspace: str
    project_id: UUID | None
    connector: str
    thread_ref: str | None
    model: str
    effort: str
    status: InstanceStatus
    waiting_for_decision: bool = False
    revision: int
    observed_at: datetime | None
    reachability: Literal["never_seen", "reachable", "stale", "offline"]
    conversation_id: UUID | None
    ended_at: datetime | None
    end_reason: str | None


class InstanceDirectory:
    def __init__(self, settings):
        self.settings = settings

    async def read(self, connection, instance_id=None, *, filters=None):
        filters = filters or {}
        where = [sql.SQL("a.cluster_id=%s")]
        values = [self.settings.cluster_id]
        if instance_id:
            where.append(sql.SQL("a.id=%s"))
            values.append(instance_id)
        if filters.get("lifecycle") == "open":
            where.append(sql.SQL("a.ended_at IS NULL"))
        if filters.get("lifecycle") == "ended":
            where.append(sql.SQL("a.ended_at IS NOT NULL"))
        for field, column in [
            ("node_id", "a.node_id"),
            ("group_id", "g.group_id"),
            ("template_id", "t.template_id"),
            ("status", "s.code"),
        ]:
            if filters.get(field) is not None:
                where.append(sql.SQL(column + "=%s"))
                values.append(filters[field])
        rows = await (
            await connection.execute(
                sql.SQL(
                    "SELECT a.*,n.ssh_user,n.identity_host,g.group_id,g.name AS group_name,"
                    "g.revision AS group_revision,t.template_id,t.name AS template_name,"
                    "t.revision AS template_revision,h.harness_id,h.name AS harness_name,"
                    "h.revision AS harness_revision,c.code AS connector,s.code AS status,"
                    "b.code AS base_group,x.provider_thread_ref,v.id AS conversation_id,"
                    "o.observed_at AS node_observed_at,r.code AS reachability,"
                    "EXISTS (SELECT 1 FROM hangar.thread_turn pending "
                    "JOIN hangar.coding_request req ON req.turn_id=pending.id "
                    "WHERE pending.instance_id=a.id AND pending.state_id IN (1,2) "
                    "AND req.closed_at IS NULL) AS waiting_for_decision "
                    "FROM hangar.agent_instance a JOIN hangar.node n ON n.id=a.node_id "
                    "JOIN hangar.agent_group_revision g ON g.id=a.group_revision_id "
                    "JOIN hangar.agent_template_revision t ON t.id=a.template_revision_id "
                    "JOIN hangar.harness_profile_revision h ON h.id=a.harness_revision_id "
                    "JOIN hangar.coding_tool c ON c.id=h.connector_id "
                    "JOIN hangar.instance_status s ON s.id=a.status_id "
                    "JOIN hangar.base_group b ON b.id=a.base_group_id "
                    "LEFT JOIN hangar.thread_binding x ON x.instance_id=a.id "
                    "LEFT JOIN hangar.conversation v ON v.instance_id=a.id "
                    "LEFT JOIN LATERAL (SELECT * FROM hangar.node_observation "
                    "WHERE node_id=n.id ORDER BY observed_at DESC,id DESC LIMIT 1) o ON true "
                    "LEFT JOIN hangar.node_reachability r ON r.id=o.reachability_id "
                    "WHERE {} ORDER BY a.created_at DESC,a.id DESC"
                ).format(sql.SQL(" AND ").join(where)),
                values,
            )
        ).fetchall()
        result = []
        now = datetime.now(UTC)
        for row in rows:
            reachability = row["reachability"] or "never_seen"
            if reachability == "reachable":
                age = (now - row["node_observed_at"]).total_seconds()
                if age > 4 * self.settings.heartbeat_interval:
                    reachability = "offline"
                elif age > 2 * self.settings.heartbeat_interval:
                    reachability = "stale"
            result.append(
                InstanceView(
                    id=row["id"],
                    label=row["label"],
                    node={
                        "id": row["node_id"],
                        "label": f"{row['ssh_user']}@{row['identity_host']}",
                    },
                    group={"id": row["group_id"], "label": row["group_name"]},
                    template={"id": row["template_id"], "label": row["template_name"]},
                    harness={"id": row["harness_id"], "label": row["harness_name"]},
                    base_group=row["base_group"],
                    bound_revisions={
                        "group": row["group_revision"],
                        "template": row["template_revision"],
                        "harness": row["harness_revision"],
                    },
                    workspace=row["workspace"],
                    project_id=row["project_id"],
                    connector=row["connector"],
                    thread_ref=row["provider_thread_ref"],
                    model=row["model"],
                    effort=row["effort"],
                    status=row["status"],
                    waiting_for_decision=row["waiting_for_decision"],
                    revision=row["revision"],
                    observed_at=row["observed_at"],
                    reachability=reachability,
                    conversation_id=row["conversation_id"],
                    ended_at=row["ended_at"],
                    end_reason=row["end_reason"],
                ).model_dump(mode="json")
            )
        if instance_id and not result:
            raise ApiError(404, "unknown_instance", "Instance does not belong to this cluster")
        return result[0] if instance_id else result
