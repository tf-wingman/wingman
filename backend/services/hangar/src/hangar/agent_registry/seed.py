"""Publish packaged definitions without modifying accepted revision snapshots."""

from uuid import UUID

from psycopg import sql
from psycopg.types.json import Jsonb
from wingman_wire.database import Database

from hangar.agent_registry.builtins import BuiltinCatalog, load_catalog

CATALOG_LOCK = 744931601
DIRECT_CODEX_ID = UUID("01a25d4e-5ef9-7124-991f-59a663f6dcd3")
DIRECT_CODEX_NAME = "Direct Coding (Codex)"


async def _entity(connection, table, record_id, name, revision, *, code=None):
    fields = {"id": record_id, "name": name, "origin_id": 1, "revision": revision}
    if code is not None:
        fields["code"] = code
    await connection.execute(
        sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT (id) DO NOTHING").format(
            sql.Identifier("hangar", table),
            sql.SQL(",").join(map(sql.Identifier, fields)),
            sql.SQL(",").join(sql.Placeholder() for _ in fields),
        ),
        tuple(fields.values()),
    )
    row = await (
        await connection.execute(
            sql.SQL("SELECT * FROM {} WHERE id=%s").format(sql.Identifier("hangar", table)),
            (record_id,),
        )
    ).fetchone()
    if row["origin_id"] != 1 or (code is not None and row["code"] != code):
        raise ValueError("A packaged definition conflicts with an existing identity")


async def _snapshot(connection, table, owner_key, owner_id, revision, body):
    existing = await (
        await connection.execute(
            sql.SQL("SELECT * FROM {} WHERE {}=%s AND revision=%s").format(
                sql.Identifier("hangar", table), sql.Identifier(owner_key)
            ),
            (owner_id, revision),
        )
    ).fetchone()
    if existing:
        if any(existing[key] != value for key, value in body.items()):
            raise ValueError("A packaged definition changed without a revision increment")
        return existing["id"], False
    values = {owner_key: owner_id, "revision": revision, **body}
    row = await (
        await connection.execute(
            sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
                sql.Identifier("hangar", table),
                sql.SQL(",").join(map(sql.Identifier, values)),
                sql.SQL(",").join(sql.Placeholder() for _ in values),
            ),
            tuple(
                Jsonb(value) if isinstance(value, list | dict) else value
                for value in values.values()
            ),
        )
    ).fetchone()
    return row["id"], True


async def _members(connection, table, revision_key, revision_id, member_key, members, created):
    if created:
        async with connection.cursor() as cursor:
            await cursor.executemany(
                sql.SQL("INSERT INTO {} ({},{}) VALUES (%s,%s)").format(
                    sql.Identifier("hangar", table),
                    sql.Identifier(revision_key),
                    sql.Identifier(member_key),
                ),
                [(revision_id, member) for member in members],
            )
        return
    rows = await (
        await connection.execute(
            sql.SQL("SELECT {} FROM {} WHERE {}=%s").format(
                sql.Identifier(member_key),
                sql.Identifier("hangar", table),
                sql.Identifier(revision_key),
            ),
            (revision_id,),
        )
    ).fetchall()
    if {row[member_key] for row in rows} != set(members):
        raise ValueError("Packaged compatibility changed without a revision increment")


async def _publish(connection, table, record_id, name, revision):
    # An older node may join after newer code published a catalog revision. It
    # verifies its historical snapshot and leaves the newer current pointer alone.
    await connection.execute(
        sql.SQL(
            "UPDATE {} SET name=%s,revision=%s,updated_at=now() WHERE id=%s AND revision<%s"
        ).format(sql.Identifier("hangar", table)),
        (name, revision, record_id, revision),
    )


async def seed_catalog(database: Database, catalog: BuiltinCatalog | None = None):
    catalog = (catalog or load_catalog()).check_identity()
    async with database.transaction() as connection:
        await connection.execute("SELECT pg_advisory_xact_lock(%s)", (CATALOG_LOCK,))
        base_groups = {
            row["code"]: row["id"]
            for row in await (
                await connection.execute("SELECT id,code FROM hangar.base_group")
            ).fetchall()
        }
        tools = {
            row["code"]: row["id"]
            for row in await (
                await connection.execute("SELECT id,code FROM hangar.coding_tool")
            ).fetchall()
        }
        custom_harness_names = {
            row["name"]
            for row in await (
                await connection.execute(
                    "SELECT lower(name) AS name FROM hangar.harness_profile "
                    "WHERE origin_id <> 1 AND deleted_at IS NULL"
                )
            ).fetchall()
        }
        # Reserve identities before their mutually referring snapshots. Current
        # revision FKs are checked at commit, when the complete catalog exists.
        for template in catalog.templates:
            await _entity(
                connection,
                "agent_template",
                template.id,
                template.name,
                template.revision,
                code=template.code,
            )
            await _entity(
                connection,
                "harness_profile",
                template.harness_id,
                template.name,
                template.harness_revision,
            )
        for group in catalog.groups:
            await _entity(connection, "agent_group", group.id, group.name, group.revision)
        if DIRECT_CODEX_NAME.lower() not in custom_harness_names:
            await _entity(connection, "harness_profile", DIRECT_CODEX_ID, DIRECT_CODEX_NAME, 1)
            revision, created = await _snapshot(
                connection,
                "harness_profile_revision",
                "harness_id",
                DIRECT_CODEX_ID,
                1,
                {
                    "name": DIRECT_CODEX_NAME,
                    "description": "Codex runtime for direct coding threads.",
                    "connector_id": tools["codex"],
                    "instructions": "",
                    "default_model": "gpt-6.1-sol",
                    "default_effort": "medium",
                },
            )
            await _members(
                connection,
                "template_in_harness_revision",
                "harness_revision_id",
                revision,
                "template_id",
                [template.id for template in catalog.templates if "direct" in template.base_groups],
                created,
            )
        for template in catalog.templates:
            revision_id, created = await _snapshot(
                connection,
                "agent_template_revision",
                "template_id",
                template.id,
                template.revision,
                {
                    "name": template.name,
                    "instructions": template.instructions,
                    "default_model": template.default_model,
                    "default_effort": template.default_effort,
                    "skill_setup": [skill.model_dump() for skill in template.skill_setup],
                    "recommended_harness_id": template.harness_id,
                },
            )
            await _members(
                connection,
                "template_in_base_group",
                "template_revision_id",
                revision_id,
                "base_group_id",
                [base_groups[code] for code in template.base_groups],
                created,
            )
            await _publish(
                connection, "agent_template", template.id, template.name, template.revision
            )
            revision_id, created = await _snapshot(
                connection,
                "harness_profile_revision",
                "harness_id",
                template.harness_id,
                template.harness_revision,
                {
                    "name": template.name,
                    "description": f"Runtime profile for {template.name}.",
                    "connector_id": tools["opencode"],
                    "instructions": "",
                    "default_model": template.default_model,
                    "default_effort": template.default_effort,
                },
            )
            await _members(
                connection,
                "template_in_harness_revision",
                "harness_revision_id",
                revision_id,
                "template_id",
                [template.id],
                created,
            )
            # An existing custom profile can already own the new name. Keep
            # the built-in's current revision until that name becomes free.
            if template.name.lower() not in custom_harness_names:
                await _publish(
                    connection,
                    "harness_profile",
                    template.harness_id,
                    template.name,
                    template.harness_revision,
                )
        for group in catalog.groups:
            revision_id, created = await _snapshot(
                connection,
                "agent_group_revision",
                "group_id",
                group.id,
                group.revision,
                {
                    "name": group.name,
                    "description": group.description,
                    "base_group_id": base_groups[group.code],
                },
            )
            templates = [
                template.id for template in catalog.templates if group.code in template.base_groups
            ]
            await _members(
                connection,
                "template_in_group_revision",
                "group_revision_id",
                revision_id,
                "template_id",
                templates,
                created,
            )
            await _publish(connection, "agent_group", group.id, group.name, group.revision)
