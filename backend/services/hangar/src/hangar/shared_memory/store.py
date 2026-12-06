"""Recall current interpretations; append corrections without mutating their sources."""

from psycopg import errors, sql
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError

from hangar.shared_memory.models import MemoryView

SELECT = (
    "SELECT m.*,k.code AS kind,c.code AS certainty FROM hangar.shared_memory m "
    "JOIN hangar.memory_kind k ON k.id=m.kind_id "
    "JOIN hangar.memory_certainty c ON c.id=m.certainty_id "
)


def view(row):
    return MemoryView.model_validate({key: row[key] for key in MemoryView.model_fields}).model_dump(
        mode="json"
    )


async def get(connection, cluster_id, memory_id):
    row = await (
        await connection.execute(
            SELECT + "WHERE m.cluster_id=%s AND m.id=%s", (cluster_id, memory_id)
        )
    ).fetchone()
    if not row:
        raise ApiError(404, "unknown_memory", "Memory ID is unknown in this cluster")
    return view(row)


async def recall(connection, cluster_id, filters):
    where = [
        sql.SQL("m.cluster_id=%s"),
        sql.SQL("NOT EXISTS (SELECT 1 FROM hangar.shared_memory n WHERE n.supersedes_id=m.id)"),
        sql.SQL("(m.project_id IS NULL OR m.project_id=%s)"),
    ]
    values = [cluster_id, filters.get("project_id")]
    for key, clause in (
        ("kind", "k.code=%s"),
        ("certainty", "c.code=%s"),
        ("term", "lower(m.term)=lower(%s)"),
    ):
        if filters.get(key) is not None:
            where.append(sql.SQL(clause))
            values.append(filters[key].strip() if key == "term" else filters[key])
    if filters.get("q"):
        where.append(sql.SQL("m.search_text @@ websearch_to_tsquery('simple',%s)"))
        values.append(filters["q"])
    rows = await (
        await connection.execute(
            sql.SQL(SELECT)
            + sql.SQL("WHERE ")
            + sql.SQL(" AND ").join(where)
            + sql.SQL(
                " ORDER BY m.certainty_id,(m.project_id IS NULL),m.created_at DESC,m.id DESC"
            ),
            values,
        )
    ).fetchall()
    return [view(row) for row in rows]


async def propose(database, settings, request, key):
    receipt = Receipt(
        database, request.actor, "propose_memory", key, request.model_dump(mode="json")
    )
    try:
        async with database.transaction() as connection:
            replay = await receipt.begin(connection)
            if replay:
                return replay
            source = await (
                await connection.execute(
                    "SELECT m.text FROM hangar.inbound_message m "
                    "JOIN hangar.agent_instance a ON a.id=m.instance_id "
                    "WHERE m.id=%s AND a.cluster_id=%s AND a.base_group_id IN (1,2)",
                    (request.source_message_id, settings.cluster_id),
                )
            ).fetchone()
            if not source or request.supporting_text not in source["text"]:
                raise ApiError(
                    422,
                    "invalid_memory_source",
                    "Cite exact wording from an original Commander DM",
                    fields=[
                        {"path": "supporting_text", "reason": "Original source wording required"}
                    ],
                )
            if request.actor.kind == "agent":
                actor = await (
                    await connection.execute(
                        "SELECT id FROM hangar.agent_instance WHERE id=%s AND cluster_id=%s "
                        "AND ended_at IS NULL",
                        (request.actor.id, settings.cluster_id),
                    )
                ).fetchone()
                if not actor:
                    raise ApiError(409, "invalid_actor", "The proposing agent is unavailable")
            if request.supersedes_id:
                parent = await (
                    await connection.execute(
                        SELECT + "WHERE m.id=%s AND m.cluster_id=%s FOR UPDATE OF m",
                        (request.supersedes_id, settings.cluster_id),
                    )
                ).fetchone()
                if not parent:
                    raise ApiError(404, "unknown_memory", "The memory being corrected is unknown")
                if (parent["kind"], parent["project_id"], (parent["term"] or "").lower()) != (
                    request.kind,
                    request.project_id,
                    (request.term or "").lower(),
                ):
                    raise ApiError(
                        422, "memory_subject_changed", "A correction retains its subject and scope"
                    )
                child = await (
                    await connection.execute(
                        "SELECT id FROM hangar.shared_memory WHERE supersedes_id=%s",
                        (parent["id"],),
                    )
                ).fetchone()
                if child:
                    raise ApiError(
                        409,
                        "memory_already_corrected",
                        "Correct the current interpretation instead",
                        blockers=[{"kind": "memory", "id": str(child["id"]), "label": None}],
                    )
            row = await (
                await connection.execute(
                    "INSERT INTO hangar.shared_memory "
                    "(cluster_id,kind_id,text,term,scope,project_id,certainty_id,"
                    "source_message_id,supporting_text,supersedes_id) VALUES "
                    "(%s,(SELECT id FROM hangar.memory_kind WHERE code=%s),%s,%s,%s,%s,"
                    "(SELECT id FROM hangar.memory_certainty WHERE code=%s),%s,%s,%s) RETURNING id",
                    (
                        settings.cluster_id,
                        request.kind,
                        request.text,
                        request.term,
                        request.scope,
                        request.project_id,
                        request.certainty,
                        request.source_message_id,
                        request.supporting_text,
                        request.supersedes_id,
                    ),
                )
            ).fetchone()
            body = await get(connection, settings.cluster_id, row["id"])
            await receipt.finish(connection, 201, body)
            return 201, body
    except errors.ForeignKeyViolation as error:
        if error.diag.constraint_name != "shared_memory_project_id_fkey":
            raise
        raise ApiError(
            422,
            "unknown_project",
            "Select an existing project for this memory",
            fields=[{"path": "project_id", "reason": "Project is unknown"}],
        ) from error
