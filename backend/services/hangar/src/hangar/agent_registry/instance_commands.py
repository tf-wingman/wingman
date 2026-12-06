"""Durable instance commands publish a reservation before provider-side effects."""

import asyncio

from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError

from hangar.agent_registry.creation import InstanceCreation
from hangar.agent_registry.gateway import NodeGateway
from hangar.agent_registry.instances import InstanceDirectory, InstanceView
from hangar.agent_registry.spawning import reserve


class InstanceCommands:
    def __init__(self, database, settings, runtime):
        self.database = database
        self.settings = settings
        self.directory = InstanceDirectory(settings)
        self.creation = InstanceCreation(database, settings, runtime)
        self.wake = asyncio.Event()
        self.registry_changed = asyncio.Event()
        self.gateway = NodeGateway(database, settings)

    async def create(self, request, key):
        receipt = Receipt(
            self.database, request.actor, "create_instance", key, request.model_dump(mode="json")
        )
        if request.node_id != self.settings.node_id:
            async with self.database.transaction() as connection:
                replay = await receipt.lookup(connection)
            if replay:
                return replay
            status, body = await self.gateway.call(
                request.node_id, "POST", "instances", body=request.model_dump(mode="json"), key=key
            )
            if status in (201, 202):
                try:
                    result = InstanceView.model_validate(body)
                    if (
                        result.node.id != request.node_id
                        or result.group.id != request.group_id
                        or result.template.id != request.template_id
                        or result.harness.id != request.harness_id
                    ):
                        raise ValueError("Mismatched instance binding")
                except ValueError as error:
                    raise ApiError(
                        503,
                        "node_api_mismatch",
                        "The hosting node returned an incompatible instance",
                    ) from error
                return status, result.model_dump(mode="json")
            if status < 400:
                raise ApiError(
                    503,
                    "node_api_mismatch",
                    "The hosting node returned an unexpected create response",
                )
            return status, body
        async with self.database.transaction() as connection:
            replay = await receipt.begin(connection)
            if replay:
                if replay[0] != 202:
                    return replay
                instance_id = replay[1]["id"]
            else:
                reserved = await reserve(connection, request, self.settings)
                instance_id = reserved["instance_id"]
                await connection.execute(
                    "INSERT INTO hangar.instance_creation (instance_id,operation_receipt_id) "
                    "VALUES (%s,%s)",
                    (instance_id, receipt.id),
                )
                pending = await self.directory.read(connection, instance_id)
                await receipt.finish(connection, 202, pending)
        try:
            result = await self.creation.process(instance_id)
        finally:
            self.wake.set()
            self.registry_changed.set()
        if result is not None:
            return result
        async with self.database.transaction() as connection:
            replay = await receipt.begin(connection)
            return replay

    async def run(self):
        while True:
            self.wake.clear()
            async with self.database.transaction() as connection:
                pending = await (
                    await connection.execute(
                        "SELECT a.id FROM hangar.agent_instance a "
                        "JOIN hangar.instance_creation c ON c.instance_id=a.id "
                        "JOIN hangar.node n ON n.id=a.node_id "
                        "LEFT JOIN hangar.thread_binding b ON b.instance_id=a.id "
                        "WHERE a.node_id=%s AND a.cluster_id=%s AND a.ended_at IS NULL "
                        "AND c.confirmed_at IS NULL AND n.deleted_at IS NULL "
                        "AND NOT n.spawning_fenced "
                        "AND (a.status_id<>5 OR b.id IS NOT NULL) "
                        "ORDER BY (c.failure_code IS NOT NULL),c.updated_at,c.id LIMIT 100",
                        (self.settings.node_id, self.settings.cluster_id),
                    )
                ).fetchall()
            results = await asyncio.gather(*(self.creation.process(row["id"]) for row in pending))
            if any(result is not None and result[0] != 202 for result in results):
                self.registry_changed.set()
                continue
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=30)
            except TimeoutError:
                pass
