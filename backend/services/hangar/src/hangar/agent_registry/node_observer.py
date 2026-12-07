"""Each runtime probes its advertised HTTPS endpoint and preserves timestamped health."""

import asyncio

import httpx
from wingman_wire.client import ServiceClient, ServiceMismatch


class NodeObserver:
    def __init__(self, database, settings, *, transport=None):
        self.database = database
        self.settings = settings
        self.transport = transport

    async def record(self, state, error_code=None):
        async with self.database.transaction() as connection:
            await connection.execute(
                "INSERT INTO hangar.node_observation (node_id,reachability_id,error_code) "
                "SELECT n.id,r.id,%s FROM hangar.node n CROSS JOIN hangar.node_reachability r "
                "WHERE n.id=%s AND n.cluster_id=%s AND n.deleted_at IS NULL AND r.code=%s",
                (error_code, self.settings.node_id, self.settings.cluster_id, state),
            )

    async def probe(self):
        async with self.database.transaction() as connection:
            node = await (
                await connection.execute(
                    "SELECT https_base FROM hangar.node WHERE id=%s AND cluster_id=%s "
                    "AND deleted_at IS NULL",
                    (self.settings.node_id, self.settings.cluster_id),
                )
            ).fetchone()
        if node is None:
            return
        try:
            peer = ServiceClient(
                node["https_base"],
                "hangar",
                ca_file=self.settings.tls.ca_file,
                allow_insecure_http=self.settings.allow_insecure_http,
                transport=self.transport,
            )
            peer.http.timeout = httpx.Timeout(5)
            async with peer:
                if (
                    peer.meta.node is None
                    or peer.meta.node.id != self.settings.node_id
                    or peer.meta.cluster is None
                    or peer.meta.cluster.id != self.settings.cluster_id
                ):
                    raise ServiceMismatch("The advertised endpoint belongs to a different runtime")
        except ValueError, ServiceMismatch:
            await self.record("offline", "node_api_mismatch")
        except httpx.HTTPError:
            await self.record("offline", "node_https_unreachable")
        else:
            await self.record("reachable")

    async def run(self):
        # The ASGI lifespan completes before the external listener begins serving.
        await asyncio.sleep(1)
        while True:
            await self.probe()
            await asyncio.sleep(self.settings.heartbeat_interval)

    async def stop(self):
        await self.record("offline", "service_stopped")
