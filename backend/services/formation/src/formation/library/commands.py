"""Library revision checks, immutable citations and index changes share one transaction."""

from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment

from formation.library.models import AddDocument, EditDocument
from formation.library.read import document, etag, library
from formation.task.control import require_actor
from formation.task.create import check_files


async def require_author(connection, actor, library_row):
    if library_row["project_manager_id"]:
        await require_actor(connection, actor, library_row["project_manager_id"])
    elif actor.kind == "agent":
        row = await (
            await connection.execute(
                "SELECT id FROM hangar.formation_instance WHERE id=%s AND ended_at IS NULL",
                (actor.id,),
            )
        ).fetchone()
        if not row:
            raise ApiError(409, "invalid_actor", "A live agent edits the Shared Library")


async def write(database, settings, library_id, request, key, if_match, *, document_id=None):
    operation = (
        "add"
        if isinstance(request, AddDocument)
        else "edit"
        if isinstance(request, EditDocument)
        else "remove"
    )
    receipt = Receipt(
        database,
        request.actor,
        f"{operation}_library_document",
        key,
        {
            "library_id": str(library_id),
            "document_id": str(document_id) if document_id else None,
            "body": request.model_dump(mode="json"),
            "if_match": if_match,
        },
    )
    async with database.transaction() as connection:
        replay = await receipt.lookup(connection)
    if replay:
        return replay
    attachment = (
        request.attachment
        if operation == "add"
        else request.changes.attachment
        if operation == "edit"
        else None
    )
    if attachment:
        await check_files(settings, [attachment])
    async with database.transaction() as connection:
        replay = await receipt.begin(connection)
        if replay:
            return replay
        row = await (
            await connection.execute(
                "SELECT id FROM formation.library WHERE id=%s FOR UPDATE",
                (library_id,),
            )
        ).fetchone()
        if not row:
            raise ApiError(404, "unknown_library", "Library ID is unknown")
        row = await library(connection, library_id=library_id)
        if if_match != etag(library_id, row["revision"]):
            raise ApiError(
                412,
                "library_changed",
                "Refresh the Library before editing its index",
                current_revision=row["revision"],
            )
        await require_author(connection, request.actor, row)
        if operation == "add":
            created = await (
                await connection.execute(
                    "INSERT INTO formation.document DEFAULT VALUES RETURNING id",
                )
            ).fetchone()
            document_id = created["id"]
            revision, title = 1, request.title
            await connection.execute(
                "INSERT INTO formation.document_in_library (library_id,document_id) VALUES (%s,%s)",
                (library_id, document_id),
            )
        else:
            current = await document(connection, library_id, document_id)
            revision = current["revision"] + 1
            title = request.changes.title or current["title"] if operation == "edit" else None
            if attachment is None and operation == "edit":
                attachment = Attachment.model_validate(current["attachment"])
        actor_kind = 1 if request.actor.kind == "commander" else 2
        if operation == "remove":
            await connection.execute(
                "UPDATE formation.document_in_library SET deleted_at=clock_timestamp(),"
                "updated_at=clock_timestamp(),removed_actor_kind_id=%s,removed_actor_agent_id=%s "
                "WHERE library_id=%s AND document_id=%s",
                (actor_kind, request.actor.id, library_id, document_id),
            )
        else:
            await connection.execute(
                "INSERT INTO formation.document_revision "
                "(document_id,revision,title,hash,filename,actor_kind_id,actor_agent_id) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    document_id,
                    revision,
                    title,
                    attachment.hash,
                    attachment.filename,
                    actor_kind,
                    request.actor.id,
                ),
            )
            await connection.execute(
                "UPDATE formation.document SET revision=%s,"
                "updated_at=clock_timestamp() WHERE id=%s",
                (revision, document_id),
            )
        next_revision = row["revision"] + 1
        await connection.execute(
            "UPDATE formation.library SET revision=%s,updated_at=clock_timestamp() WHERE id=%s",
            (next_revision, library_id),
        )
        body = {"library_id": str(library_id), "revision": next_revision}
        if operation == "remove":
            body["removed_id"] = str(document_id)
        else:
            body.update(document_id=str(document_id), attachment=attachment.model_dump(mode="json"))
        status = 201 if operation == "add" else 200
        await receipt.finish(connection, status, body)
        return status, body
