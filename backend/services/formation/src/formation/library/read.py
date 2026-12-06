"""One committed library membership revision determines both its listing and INDEX.md."""

from wingman_wire.errors import ApiError


def etag(library_id, revision):
    return f'"library-{library_id}-{revision}"'


async def library(connection, *, library_id=None, project_id=None, shared=False):
    row = await (
        await connection.execute(
            "SELECT l.*,p.project_manager_id FROM formation.library l "
            "LEFT JOIN formation.project p ON p.id=l.project_id "
            "WHERE ((%s::uuid IS NOT NULL AND l.id=%s) "
            "OR (%s::uuid IS NOT NULL AND l.project_id=%s) "
            "OR (%s AND l.project_id IS NULL))",
            (library_id, library_id, project_id, project_id, shared),
        )
    ).fetchone()
    if not row:
        raise ApiError(404, "unknown_library", "Library ID is unknown")
    return row


async def documents(connection, library_id):
    return await (
        await connection.execute(
            "SELECT d.id,r.title,r.filename,r.hash,r.revision "
            "FROM formation.document_in_library m "
            "JOIN formation.document d ON d.id=m.document_id "
            "JOIN formation.document_revision r ON r.document_id=d.id AND r.revision=d.revision "
            "WHERE m.library_id=%s AND m.deleted_at IS NULL "
            'ORDER BY r.filename COLLATE "C",r.title COLLATE "C",d.id',
            (library_id,),
        )
    ).fetchall()


async def document(connection, library_id, document_id, revision=None):
    row = await (
        await connection.execute(
            "SELECT d.id,r.title,r.filename,r.hash,r.revision FROM formation.document d "
            "JOIN formation.document_in_library m ON m.document_id=d.id "
            "JOIN formation.document_revision r ON r.document_id=d.id "
            "AND r.revision=COALESCE(%s::bigint,d.revision) "
            "WHERE d.id=%s AND m.library_id=%s "
            "AND (%s::bigint IS NOT NULL OR m.deleted_at IS NULL)",
            (revision, document_id, library_id, revision),
        )
    ).fetchone()
    if not row:
        raise ApiError(404, "unknown_document", "Document or requested citation is unknown")
    return {
        "id": str(row["id"]),
        "revision": row["revision"],
        "title": row["title"],
        "attachment": {"hash": row["hash"], "filename": row["filename"]},
    }


def markdown(rows, documents_url):
    def escape(value):
        return (
            value.replace("\\", "\\\\")
            .replace("[", "\\[")
            .replace("]", "\\]")
            .replace("\n", " ")
            .replace("\r", " ")
        )

    lines = ["# Library", ""]
    for row in rows:
        lines.append(
            f"- [{escape(row['title'])}]({documents_url}/{row['id']}?revision={row['revision']})"
            f" — {escape(row['filename'])}"
        )
    if not rows:
        lines.append("No documents.")
    return "\n".join(lines) + "\n"
