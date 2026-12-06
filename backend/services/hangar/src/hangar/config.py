"""Node-targeted Config writes go to the owner; drift reads contain handles only."""

from datetime import UTC, datetime

from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import ConfigResult, ConfigView

from hangar.agent_registry.gateway import NodeGateway
from hangar.agent_registry.nodes import NodeDirectory


class HangarConfig:
    def __init__(self, local, *, gateway=None):
        self.local = local
        self.database, self.settings = local.database, local.settings
        self.gateway = gateway or NodeGateway(self.database, self.settings)

    async def drift(self):
        now = datetime.now(UTC)
        async with self.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            nodes = await NodeDirectory(self.database, self.settings).read(connection, now=now)
            rows = await (
                await connection.execute(
                    "SELECT c.target_id,c.effective,c.updated_at FROM hangar.config_setting c "
                    "JOIN hangar.node n ON n.id=c.target_id "
                    "WHERE c.key='commander_handles' AND n.cluster_id=%s AND n.deleted_at IS NULL",
                    (self.settings.cluster_id,),
                )
            ).fetchall()
        mappings = {str(row["target_id"]): row for row in rows}
        observed, unknown = [], []
        for node in nodes:
            reference = {"id": node["id"], "label": f"{node['ssh']['user']}@{node['ssh']['host']}"}
            mapping = mappings.get(node["id"])
            local = node["id"] == str(self.settings.node_id)
            if mapping and (local or node["reachability"] == "reachable"):
                observed.append(
                    {
                        "node": reference,
                        "handles": mapping["effective"],
                        "observed_at": mapping["updated_at"] if local else node["observed_at"],
                    }
                )
            else:
                unknown.append(
                    {
                        "node": reference,
                        "reason": node["reachability"] if mapping else "config_not_observed",
                    }
                )
        return {
            "different": any(row["handles"] != observed[0]["handles"] for row in observed[1:]),
            "observed_nodes": observed,
            "unknown_nodes": unknown,
        }

    async def read(self, *, node_id=None):
        if node_id is None or node_id == self.settings.node_id:
            body = await self.local.read()
        else:
            status, body = await self.gateway.call(
                node_id, "GET", "config", params={"node_id": str(node_id)}
            )
            if status >= 400:
                raise ApiError(status, **body)
            try:
                parsed = ConfigView.model_validate(body)
                if (
                    status != 200
                    or parsed.target.service != "hangar"
                    or parsed.target.id != node_id
                ):
                    raise ValueError("Wrong Config target")
            except ValueError as error:
                raise ApiError(
                    503, "node_api_mismatch", "The node returned incompatible Config"
                ) from error
        body["drift"] = await self.drift()
        return body

    async def patch(self, patch, key, precondition):
        if patch.target.service != "hangar" or patch.target.id == self.settings.node_id:
            return await self.local.patch(patch, key, precondition)
        receipt = Receipt(
            self.database,
            patch.actor,
            f"config:{patch.target.id}",
            key,
            {"body": patch.model_dump(mode="json"), "if_match": precondition},
        )
        async with self.database.transaction() as connection:
            replay = await receipt.lookup(connection)
        if replay:
            return replay
        status, body = await self.gateway.call(
            patch.target.id,
            "PATCH",
            "config",
            body=patch.model_dump(mode="json"),
            key=key,
            if_match=precondition,
        )
        if status >= 400:
            raise ApiError(status, **body)
        try:
            if status == 200:
                result = ConfigResult.model_validate(body)
                if result.target != patch.target:
                    raise ValueError("Wrong Config target")
            elif status == 202:
                if body.get("target") != patch.target.model_dump(mode="json"):
                    raise ValueError("Wrong pending Config target")
            else:
                raise ValueError("Unexpected Config result")
        except ValueError as error:
            raise ApiError(
                503, "node_api_mismatch", "The node returned incompatible Config"
            ) from error
        return status, body
