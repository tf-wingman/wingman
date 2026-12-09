"""Route runtime commands to their registered owner over verified Hangar HTTPS."""

from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from wingman_wire.client import ServiceClient, ServiceMismatch
from wingman_wire.errors import ApiError
from wingman_wire.models import ErrorBody


class NodeGateway:
    def __init__(self, database, settings, *, transport=None):
        self.database = database
        self.settings = settings
        self.transport = transport

    @asynccontextmanager
    async def peer(self, node_id: UUID):
        async with self.database.transaction() as connection:
            node = await (
                await connection.execute(
                    "SELECT https_base FROM hangar.node WHERE id=%s AND cluster_id=%s "
                    "AND deleted_at IS NULL AND NOT spawning_fenced",
                    (node_id, self.settings.cluster_id),
                )
            ).fetchone()
        if node is None:
            raise ApiError(
                409, "node_not_available", "The target node is not an active unfenced member"
            )
        try:
            async with ServiceClient(
                node["https_base"],
                "hangar",
                ca_file=self.settings.tls.ca_file,
                allow_insecure_http=self.settings.allow_insecure_http,
                transport=self.transport,
            ) as peer:
                if (
                    peer.meta.node is None
                    or peer.meta.node.id != node_id
                    or peer.meta.cluster is None
                    or peer.meta.cluster.id != self.settings.cluster_id
                ):
                    raise ServiceMismatch("Runtime owner identity does not match its membership")
                yield peer
        except (ServiceMismatch, ValueError) as error:
            raise ApiError(
                503,
                "node_api_mismatch",
                "The hosting node returned an incompatible API identity or response",
            ) from error
        except httpx.HTTPError as error:
            raise ApiError(
                503, "node_unreachable", "The hosting node could not be reached", retryable=True
            ) from error

    async def call(
        self, node_id: UUID, method, path, *, body=None, key=None, if_match=None, params=None
    ):
        headers = {"Idempotency-Key": key} if key is not None else {}
        if if_match is not None:
            headers["If-Match"] = if_match
        async with self.peer(node_id) as peer:
            response = await peer.http.request(
                method, path, json=body, headers=headers, params=params
            )
            result = response.json()
            if response.status_code >= 400:
                result = ErrorBody.model_validate(result).model_dump(mode="json")
            return response.status_code, result
