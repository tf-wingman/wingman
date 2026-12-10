"""Explicit local tool discovery makes its observed model catalog available to harnesses."""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Request
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.http import representation
from wingman_wire.models import WireModel

from hangar.agent_registry.capabilities import record
from hangar.agent_registry.catalog_models import Command
from hangar.agent_registry.model_catalog import CodingTool, SupportedSetting, model_catalog
from hangar.coding_agent_connector.runtime import CONNECTOR_IDS


class ProbeView(WireModel):
    node_id: UUID
    connector: Literal["codex"]
    supported_settings: list[SupportedSetting]
    capabilities: dict
    observed_at: datetime


def configure(app):
    app.state.capabilities.append("connector_probe")
    router = APIRouter(prefix=app.state.settings.api_prefix)

    @router.get("/coding-tools", response_model=list[CodingTool])
    async def coding_tools(node_id: UUID | None = None):
        tools = model_catalog()
        if node_id is None:
            return list(tools.values())
        async with app.state.database.transaction() as connection:
            node = await (
                await connection.execute(
                    "SELECT id FROM hangar.node "
                    "WHERE id=%s AND cluster_id=%s AND deleted_at IS NULL",
                    (node_id, app.state.settings.cluster_id),
                )
            ).fetchone()
            if not node:
                raise ApiError(404, "unknown_node", "The selected node is unavailable")
            rows = await (
                await connection.execute(
                    "SELECT DISTINCT ON (c.code) c.code,o.supported_settings,o.capabilities "
                    "FROM hangar.connector_observation o JOIN hangar.coding_tool c "
                    "ON c.id=o.connector_id WHERE o.node_id=%s "
                    "ORDER BY c.code,o.observed_at DESC,o.id DESC",
                    (node_id,),
                )
            ).fetchall()
        observed = {row["code"]: row for row in rows}
        return [for_node(tool, observed.get(tool.connector)) for tool in tools.values()]

    @router.post("/coding-tools/{connector}/probes", response_model=ProbeView, status_code=201)
    async def probe(
        connector: Literal["codex"],
        body: Command,
        request: Request,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
    ):
        database, settings = app.state.database, app.state.settings
        receipt = Receipt(
            database,
            body.actor,
            "probe_coding_tool",
            key,
            {
                "node_id": str(settings.node_id),
                "connector": connector,
            },
        )
        async with database.transaction() as connection:
            replay = await receipt.lookup(connection)
        if replay:
            return representation(request, replay[1], status=replay[0])
        try:
            provider = await app.state.runtime.provider(
                Path.cwd(), connector_id=CONNECTOR_IDS[connector]
            )
        except Exception as error:
            raise ApiError(
                503,
                "connector_unavailable",
                "The local coding tool could not be queried",
                retryable=True,
            ) from error
        async with database.transaction() as connection:
            replay = await receipt.begin(connection)
            if replay:
                return representation(request, replay[1], status=replay[0])
            node = await (
                await connection.execute(
                    "SELECT id FROM hangar.node WHERE id=%s AND cluster_id=%s "
                    "AND deleted_at IS NULL AND NOT spawning_fenced FOR SHARE",
                    (settings.node_id, settings.cluster_id),
                )
            ).fetchone()
            if not node:
                raise ApiError(409, "node_unavailable", "Probe an active unfenced hosting node")
            result = await record(
                connection,
                settings.node_id,
                provider,
                provider.supported_settings,
                connector_id=CONNECTOR_IDS[connector],
            )
            result.update(node_id=str(settings.node_id), connector=connector)
            saved = ProbeView.model_validate(result).model_dump(mode="json")
            await receipt.finish(connection, 201, saved)
        return representation(request, saved, status=201)

    app.include_router(router)


def for_node(tool, observation):
    if observation is None:
        return tool
    known = {setting.model: setting.efforts for setting in tool.models}
    reported = {
        setting["model"]: setting["efforts"] for setting in observation["supported_settings"]
    }
    offered = observation["capabilities"].get("models_offered") or reported
    if not offered:
        return tool
    fallback = ["default"] if tool.connector == "opencode" else []
    return CodingTool(
        connector=tool.connector,
        name=tool.name,
        models=[
            SupportedSetting(model=model, efforts=reported.get(model) or known.get(model, fallback))
            for model in sorted(set(offered) | reported.keys())
        ],
    )
