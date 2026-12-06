"""Cluster-wide reads of current and retired definition identities."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg import sql
from wingman_wire.errors import ApiError
from wingman_wire.models import Reference, WireModel

from hangar.agent_registry.builtins import BaseGroup, SkillSetup

Collection = Literal["templates", "groups", "harnesses"]


class Definition(WireModel):
    id: UUID
    name: str
    revision: int
    origin: Literal["built_in", "custom"]
    retired_at: datetime | None


class TemplateView(Definition):
    code: str
    instructions: str
    default_model: str
    default_effort: str
    skill_setup: list[SkillSetup]
    compatible_groups: list[Reference]
    recommended_profile: Reference | None


class GroupView(Definition):
    description: str
    base_group: BaseGroup
    compatible_template_ids: list[UUID]
    cardinality: Literal["cluster", "node", "project", "many"]
    worker_eligible: bool
    source_id: UUID | None
    source_revision: int | None
    live_usage: int


class SupportedSetting(WireModel):
    model: str
    efforts: list[str]


class HarnessView(Definition):
    description: str
    connector: str
    instructions: str
    default_model: str
    default_effort: str
    compatible_template_ids: list[UUID]
    supported_settings: list[SupportedSetting]
    capabilities: dict
    source_id: UUID | None
    source_revision: int | None
    live_usage: int


MODELS = {"templates": TemplateView, "groups": GroupView, "harnesses": HarnessView}
TABLES = {
    "templates": ("agent_template", "agent_template_revision", "template_id"),
    "groups": ("agent_group", "agent_group_revision", "group_id"),
    "harnesses": ("harness_profile", "harness_profile_revision", "harness_id"),
}


class Catalog:
    async def installed(self, connection, connector_id):
        rows = await (
            await connection.execute(
                "SELECT DISTINCT ON (o.node_id) o.*,n.ssh_user,n.identity_host "
                "FROM hangar.connector_observation o JOIN hangar.node n ON n.id=o.node_id "
                "WHERE o.connector_id=%s AND n.deleted_at IS NULL "
                "ORDER BY o.node_id,o.observed_at DESC,o.id DESC",
                (connector_id,),
            )
        ).fetchall()
        models = {}
        observations = []
        for row in rows:
            for setting in row["supported_settings"]:
                models.setdefault(setting["model"], set()).update(setting["efforts"])
            observations.append(
                {
                    "node": {
                        "id": row["node_id"],
                        "label": f"{row['ssh_user']}@{row['identity_host']}",
                    },
                    "observed_at": row["observed_at"],
                    "capabilities": row["capabilities"],
                }
            )
        return (
            [
                {"model": model, "efforts": sorted(efforts)}
                for model, efforts in sorted(models.items())
            ],
            {"observations": observations} if observations else {},
        )

    async def read(self, connection, collection: Collection, record_id=None, *, active=False):
        table, revision_table, owner_key = TABLES[collection]
        where = []
        values = []
        if record_id:
            where.append(sql.SQL("e.id=%s"))
            values.append(record_id)
        if active:
            where.append(sql.SQL("e.deleted_at IS NULL"))
        rows = await (
            await connection.execute(
                sql.SQL(
                    "SELECT e.*,r.id AS snapshot_id,o.code AS origin FROM {} e "
                    "JOIN {} r ON r.{}=e.id AND r.revision=e.revision "
                    "JOIN hangar.definition_origin o ON o.id=e.origin_id {} "
                    'ORDER BY e.name COLLATE "C",e.id'
                ).format(
                    sql.Identifier("hangar", table),
                    sql.Identifier("hangar", revision_table),
                    sql.Identifier(owner_key),
                    sql.SQL("WHERE ") + sql.SQL(" AND ").join(where) if where else sql.SQL(""),
                ),
                values,
            )
        ).fetchall()
        output = []
        for entity in rows:
            snapshot = await (
                await connection.execute(
                    sql.SQL("SELECT * FROM {} WHERE id=%s").format(
                        sql.Identifier("hangar", revision_table)
                    ),
                    (entity["snapshot_id"],),
                )
            ).fetchone()
            common = {
                "id": entity["id"],
                "name": entity["name"],
                "revision": entity["revision"],
                "origin": entity["origin"],
                "retired_at": entity["deleted_at"],
            }
            if collection == "templates":
                groups = await (
                    await connection.execute(
                        """
                    SELECT g.id,g.name AS label FROM hangar.agent_group g
                    JOIN hangar.agent_group_revision r ON r.group_id=g.id AND r.revision=g.revision
                    JOIN hangar.template_in_group_revision t ON t.group_revision_id=r.id
                    JOIN hangar.template_in_base_group b
                        ON b.base_group_id=r.base_group_id AND b.template_revision_id=%s
                    WHERE t.template_id=%s AND g.deleted_at IS NULL
                    ORDER BY g.name COLLATE "C",g.id
                """,
                        (snapshot["id"], entity["id"]),
                    )
                ).fetchall()
                profile = None
                if snapshot["recommended_harness_id"]:
                    profile = await (
                        await connection.execute(
                            "SELECT id,name AS label FROM hangar.harness_profile WHERE id=%s",
                            (snapshot["recommended_harness_id"],),
                        )
                    ).fetchone()
                if profile is None and snapshot["recommended_harness_id"]:
                    profile = {"id": snapshot["recommended_harness_id"], "label": None}
                body = common | {
                    "code": entity["code"],
                    "instructions": snapshot["instructions"],
                    "default_model": snapshot["default_model"],
                    "default_effort": snapshot["default_effort"],
                    "skill_setup": snapshot["skill_setup"],
                    "compatible_groups": groups,
                    "recommended_profile": profile,
                }
            else:
                is_group = collection == "groups"
                relation = (
                    "template_in_group_revision" if is_group else "template_in_harness_revision"
                )
                revision_key = "group_revision_id" if is_group else "harness_revision_id"
                members = await (
                    await connection.execute(
                        sql.SQL(
                            "SELECT template_id FROM {} WHERE {}=%s ORDER BY template_id"
                        ).format(sql.Identifier("hangar", relation), sql.Identifier(revision_key)),
                        (snapshot["id"],),
                    )
                ).fetchall()
                body = common | {
                    "description": snapshot["description"],
                    "compatible_template_ids": [member["template_id"] for member in members],
                    "source_id": entity["source_id"],
                    "source_revision": entity["source_revision"],
                    "live_usage": (
                        await (
                            await connection.execute(
                                sql.SQL(
                                    "SELECT count(*) AS count FROM hangar.agent_instance a "
                                    "JOIN {} r ON r.id=a.{} WHERE r.{}=%s AND a.ended_at IS NULL"
                                ).format(
                                    sql.Identifier("hangar", revision_table),
                                    sql.Identifier(
                                        "group_revision_id" if is_group else "harness_revision_id"
                                    ),
                                    sql.Identifier(owner_key),
                                ),
                                (entity["id"],),
                            )
                        ).fetchone()
                    )["count"],
                }
                if is_group:
                    base = await (
                        await connection.execute(
                            "SELECT code,cardinality,worker_eligible FROM hangar.base_group "
                            "WHERE id=%s",
                            (snapshot["base_group_id"],),
                        )
                    ).fetchone()
                    body |= {
                        "base_group": base["code"],
                        "cardinality": base["cardinality"],
                        "worker_eligible": base["worker_eligible"],
                    }
                else:
                    tool = await (
                        await connection.execute(
                            "SELECT code FROM hangar.coding_tool WHERE id=%s",
                            (snapshot["connector_id"],),
                        )
                    ).fetchone()
                    supported_settings, capabilities = await self.installed(
                        connection, snapshot["connector_id"]
                    )
                    body |= {
                        "connector": tool["code"],
                        "instructions": snapshot["instructions"],
                        "default_model": snapshot["default_model"],
                        "default_effort": snapshot["default_effort"],
                        "supported_settings": supported_settings,
                        "capabilities": capabilities,
                    }
            output.append(MODELS[collection].model_validate(body).model_dump(mode="json"))
        if record_id and not output:
            raise ApiError(404, "unknown_definition", "Definition ID is unknown")
        return output[0] if record_id else output
