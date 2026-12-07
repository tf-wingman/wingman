"""Revisioned catalog writes serialize with instance binding on the definition row."""

from psycopg import errors, sql
from wingman_wire.database import Receipt, fingerprint
from wingman_wire.errors import ApiError

from hangar.agent_registry.catalog import TABLES, Catalog
from hangar.agent_registry.catalog_models import GroupDefinition, HarnessDefinition
from hangar.agent_registry.model_catalog import model_catalog


async def insert(connection, table, values):
    return await (
        await connection.execute(
            sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
                sql.Identifier("hangar", table),
                sql.SQL(",").join(map(sql.Identifier, values)),
                sql.SQL(",").join(sql.Placeholder() for _ in values),
            ),
            tuple(values.values()),
        )
    ).fetchone()


async def validate(connection, collection, values, current):
    templates = await (
        await connection.execute(
            "SELECT t.id,r.id AS revision_id FROM hangar.agent_template t "
            "JOIN hangar.agent_template_revision r ON r.template_id=t.id "
            "AND r.revision=t.revision WHERE t.id=ANY(%s) "
            "AND t.deleted_at IS NULL ORDER BY t.id FOR SHARE OF t",
            (values.compatible_template_ids,),
        )
    ).fetchall()
    if len(templates) != len(values.compatible_template_ids):
        raise ApiError(
            422,
            "unavailable_template",
            "Select active templates",
            fields=[{"path": "compatible_template_ids", "reason": "Template is unavailable"}],
        )
    if collection == "groups":
        base = await (
            await connection.execute(
                "SELECT id FROM hangar.base_group WHERE code=%s", (values.base_group,)
            )
        ).fetchone()
        compatible = await (
            await connection.execute(
                "SELECT count(*) AS count FROM hangar.template_in_base_group "
                "WHERE base_group_id=%s AND template_revision_id=ANY(%s)",
                (base["id"], [row["revision_id"] for row in templates]),
            )
        ).fetchone()
        if compatible["count"] != len(templates):
            raise ApiError(
                422,
                "incompatible_template",
                "Templates must support the base responsibility",
                fields=[{"path": "compatible_template_ids", "reason": "Incompatible group"}],
            )
        return {"base_group_id": base["id"]}
    tool = await (
        await connection.execute(
            "SELECT id FROM hangar.coding_tool WHERE code=%s", (values.connector,)
        )
    ).fetchone()
    choices = model_catalog().get(values.connector)
    if not tool or not choices:
        raise ApiError(
            422,
            "connector_unavailable",
            "Select a coding tool from the catalog",
            fields=[{"path": "connector", "reason": "Unknown coding tool"}],
        )
    if current and all(
        current[field] == getattr(values, field)
        for field in ("connector", "default_model", "default_effort")
    ):
        return {"connector_id": tool["id"]}
    efforts = {
        effort
        for row in choices.models
        if row.model == values.default_model
        for effort in row.efforts
    }
    if values.default_effort not in efforts:
        # Existing integrations can also select settings observed by a local probe.
        observed, _ = await Catalog().installed(connection, tool["id"])
        for row in observed:
            if row["model"] == values.default_model:
                efforts.update(row["efforts"])
    if values.default_effort not in efforts:
        field = "default_effort" if efforts else "default_model"
        raise ApiError(
            422,
            "unsupported_setting",
            "Choose a model and effort offered for this coding tool",
            fields=[{"path": field, "reason": "Unavailable for the selected coding tool"}],
        )
    return {"connector_id": tool["id"]}


async def snapshot(connection, collection, record_id, revision, values, native):
    _, table, owner = TABLES[collection]
    body = values.model_dump(exclude={"compatible_template_ids", "base_group", "connector"})
    row = await insert(
        connection, table, {owner: record_id, "revision": revision, **body, **native}
    )
    group = collection == "groups"
    relation = "template_in_group_revision" if group else "template_in_harness_revision"
    key = "group_revision_id" if group else "harness_revision_id"
    for template_id in sorted(values.compatible_template_ids):
        await insert(connection, relation, {key: row["id"], "template_id": template_id})


async def write(
    database, collection, request, key, *, record_id=None, operation="add", if_match=None
):
    receipt = Receipt(
        database,
        request.actor,
        f"{operation}_{collection}",
        key,
        {
            "id": str(record_id) if record_id else None,
            "body": request.model_dump(mode="json"),
            "if_match": if_match,
        },
    )
    try:
        async with database.transaction() as connection:
            replay = await receipt.begin(connection)
            if replay:
                return replay
            table, revision_table, owner = TABLES[collection]
            current = None
            if record_id:
                row = await (
                    await connection.execute(
                        sql.SQL("SELECT * FROM {} WHERE id=%s FOR UPDATE").format(
                            sql.Identifier("hangar", table)
                        ),
                        (record_id,),
                    )
                ).fetchone()
                if not row:
                    raise ApiError(404, "unknown_definition", "Definition ID is unknown")
                current = await Catalog().read(connection, collection, record_id)
                if operation != "clone" and if_match != f'"{fingerprint(current)}"':
                    raise ApiError(
                        412,
                        "definition_changed",
                        "Refresh the definition before changing it",
                        current_revision=current["revision"],
                    )
                if current["retired_at"]:
                    raise ApiError(409, "definition_retired", "This definition is already retired")
                if operation != "clone" and current["origin"] != "custom":
                    raise ApiError(
                        409, "built_in_definition", "Clone a built-in before changing it"
                    )
                if operation == "clone" and request.source_revision != current["revision"]:
                    raise ApiError(
                        412,
                        "definition_changed",
                        "Refresh the source before cloning it",
                        current_revision=current["revision"],
                    )
            model = GroupDefinition if collection == "groups" else HarnessDefinition
            if operation == "add":
                values = request.definition
            else:
                fields = {name: current[name] for name in model.model_fields}
                if operation in ("edit", "clone"):
                    changes = request.changes if operation == "edit" else request.overrides
                    fields.update(changes.model_dump(exclude_unset=True))
                values = model.model_validate(fields)
            if operation == "remove":
                blockers = await (
                    await connection.execute(
                        sql.SQL(
                            "SELECT a.id,a.label FROM hangar.agent_instance a "
                            "JOIN {} r ON r.id=a.{} WHERE r.{}=%s AND a.ended_at IS NULL "
                            "ORDER BY a.id"
                        ).format(
                            sql.Identifier("hangar", revision_table),
                            sql.Identifier(
                                "group_revision_id"
                                if collection == "groups"
                                else "harness_revision_id"
                            ),
                            sql.Identifier(owner),
                        ),
                        (record_id,),
                    )
                ).fetchall()
                if blockers:
                    raise ApiError(
                        409,
                        "definition_in_use",
                        "Live instances still reference this definition",
                        blockers=[
                            {"kind": "live_instance", "id": str(row["id"]), "label": row["label"]}
                            for row in blockers
                        ],
                    )
                # Retirement changes no configuration and does not require an online connector.
                retired = await (
                    await connection.execute(
                        sql.SQL(
                            "UPDATE {} SET deleted_at=clock_timestamp(),"
                            "updated_at=clock_timestamp() WHERE id=%s RETURNING deleted_at"
                        ).format(sql.Identifier("hangar", table)),
                        (record_id,),
                    )
                ).fetchone()
                result = {
                    "id": str(record_id),
                    "retired_at": retired["deleted_at"].isoformat(),
                    "revision": current["revision"],
                }
            else:
                native = await validate(connection, collection, values, current)
                revision = current["revision"] + 1 if operation == "edit" else 1
                if operation in ("add", "clone"):
                    row = await insert(
                        connection,
                        table,
                        {
                            "name": values.name,
                            "origin_id": 2,
                            "source_id": record_id if operation == "clone" else None,
                            "source_revision": current["revision"]
                            if operation == "clone"
                            else None,
                        },
                    )
                    record_id = row["id"]
                await snapshot(connection, collection, record_id, revision, values, native)
                if operation == "edit":
                    await connection.execute(
                        sql.SQL(
                            "UPDATE {} SET name=%s,revision=%s,updated_at=clock_timestamp() "
                            "WHERE id=%s"
                        ).format(sql.Identifier("hangar", table)),
                        (values.name, revision, record_id),
                    )
                result = await Catalog().read(connection, collection, record_id)
            status = 201 if operation in ("add", "clone") else 200
            await receipt.finish(connection, status, result)
            return status, result
    except errors.UniqueViolation as error:
        if error.diag.constraint_name not in (
            "agent_group_active_name_idx",
            "harness_profile_active_name_idx",
        ):
            raise
        raise ApiError(
            409,
            "definition_name_exists",
            "An active definition already has this name",
            fields=[{"path": "name", "reason": "Name must be unique among active definitions"}],
        ) from error
