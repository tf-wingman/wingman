"""Cluster-wide transcript search applies all entry filters to the same stored message."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg import sql
from pydantic import AwareDatetime, Field, model_validator
from wingman_wire.models import Reference, WireModel

from hangar.conversation.record import EntryKind


class SearchQuery(WireModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None
    agent_id: UUID | None = None
    node_id: UUID | None = None
    task_id: UUID | None = None
    platform: Literal["telegram", "discord"] | None = None
    kind: EntryKind | None = None
    from_at: AwareDatetime | None = Field(default=None, alias="from")
    until: AwareDatetime | None = None
    q: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def valid_range(self):
        if self.from_at and self.until and self.until <= self.from_at:
            raise ValueError("until must be after from")
        return self


class Anchor(WireModel):
    entry_id: UUID
    sequence: int


class ConversationView(WireModel):
    id: UUID
    agent: Reference
    node: Reference
    latest_at: datetime | None
    latest_sequence: int
    matching_anchors: list[Anchor]


def entry_conditions(filters):
    conditions = []
    values = []
    for key, clause in [
        ("task_id", "e.task_id=%s"),
        ("kind", "k.code=%s"),
        ("from", "e.at>=%s"),
        ("until", "e.at<%s"),
    ]:
        if filters.get(key) is not None:
            conditions.append(sql.SQL(clause))
            values.append(filters[key])
    if filters.get("q"):
        conditions.append(sql.SQL("e.search_text @@ websearch_to_tsquery('simple',%s)"))
        values.append(filters["q"])
    if filters.get("platform"):
        conditions.append(
            sql.SQL(
                "EXISTS (SELECT 1 FROM hangar.inbound_message m "
                "JOIN hangar.chat_account c ON c.id=m.account_id "
                "JOIN hangar.chat_platform p ON p.id=c.platform_id "
                "WHERE m.id=e.source_message_id AND p.code=%s)"
            )
        )
        values.append(filters["platform"])
    return conditions, values


async def search(connection, cluster_id, filters):
    conditions, entry_values = entry_conditions(filters)
    where = [sql.SQL("a.cluster_id=%s")]
    values = [cluster_id]
    for key, column in [("agent_id", "a.id"), ("node_id", "a.node_id")]:
        if filters.get(key) is not None:
            where.append(sql.SQL(column + "=%s"))
            values.append(filters[key])
    if conditions:
        where.append(
            sql.SQL(
                "EXISTS (SELECT 1 FROM hangar.conversation_entry e "
                "JOIN hangar.conversation_entry_kind k ON k.id=e.kind_id "
                "WHERE e.conversation_id=c.id AND {})"
            ).format(sql.SQL(" AND ").join(conditions))
        )
        values += entry_values
    rows = await (
        await connection.execute(
            sql.SQL(
                "SELECT c.*,a.label,a.node_id,n.ssh_user,n.identity_host "
                "FROM hangar.conversation c "
                "JOIN hangar.agent_instance a ON a.id=c.instance_id "
                "JOIN hangar.node n ON n.id=a.node_id "
                "WHERE {} ORDER BY c.latest_at DESC NULLS LAST,c.id DESC"
            ).format(sql.SQL(" AND ").join(where)),
            values,
        )
    ).fetchall()
    result = []
    for row in rows:
        anchors = []
        if conditions:
            anchors = await (
                await connection.execute(
                    sql.SQL(
                        "SELECT e.id AS entry_id,e.sequence FROM hangar.conversation_entry e "
                        "JOIN hangar.conversation_entry_kind k ON k.id=e.kind_id "
                        "WHERE e.conversation_id=%s AND {} ORDER BY e.sequence"
                    ).format(sql.SQL(" AND ").join(conditions)),
                    [row["id"], *entry_values],
                )
            ).fetchall()
        result.append(
            ConversationView(
                id=row["id"],
                agent={"id": row["instance_id"], "label": row["label"]},
                node={"id": row["node_id"], "label": f"{row['ssh_user']}@{row['identity_host']}"},
                latest_at=row["latest_at"],
                latest_sequence=row["latest_sequence"],
                matching_anchors=anchors,
            ).model_dump(mode="json")
        )
    return result
