"""Forwarded runtime commands retain their payload/key and never reserve on the caller."""

from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from hangar.agent_registry.gateway import NodeGateway
from hangar.agent_registry.instance_commands import InstanceCommands
from hangar.agent_registry.instances import InstanceDirectory
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError


@pytest.fixture
async def remote(creation_job):
    node_id = uuid4()
    async with creation_job.database.transaction() as connection:
        await connection.execute(
            "INSERT INTO hangar.node "
            "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
            "VALUES (%s,%s,'owner','secondary',2,'https://secondary/prefix/api/v1','secondary')",
            (node_id, creation_job.settings.cluster_id),
        )
        body = await InstanceDirectory(creation_job.settings).read(
            connection, creation_job.instance_id
        )
    body["id"] = str(uuid4())
    body["node"] = {"id": str(node_id), "label": "owner@secondary"}
    body["status"] = "idle"
    body["thread_ref"] = "remote-native-thread"
    return node_id, body


def meta(job, node_id):
    return {
        "service": "hangar",
        "deployment": {"id": str(uuid4()), "label": "Secondary"},
        "api_major": 1,
        "server_time": datetime.now(UTC).isoformat(),
        "capabilities": [],
        "public_web_bases": {},
        "node": {"id": str(node_id), "label": "Secondary"},
        "cluster": {"id": str(job.settings.cluster_id), "label": "Cluster"},
    }


async def test_forwarded_create_preserves_payload_and_key(creation_job, remote):
    node_id, response_body = remote
    request = creation_job.request.model_copy(update={"node_id": node_id})
    calls = []

    def route(http_request):
        calls.append(http_request)
        if http_request.url.path.endswith("/meta"):
            return httpx.Response(200, json=meta(creation_job, node_id))
        assert (
            http_request.method == "POST"
            and str(http_request.url) == "https://secondary/prefix/api/v1/instances"
        )
        assert http_request.headers["Idempotency-Key"] == "remote-create-key"
        import json

        assert json.loads(http_request.content) == request.model_dump(mode="json")
        return httpx.Response(201, json=response_body)

    commands = InstanceCommands(creation_job.database, creation_job.settings, None)
    commands.gateway = NodeGateway(
        creation_job.database, creation_job.settings, transport=httpx.MockTransport(route)
    )
    result = await commands.create(request, "remote-create-key")
    assert result == (201, response_body) and len(calls) == 2
    async with creation_job.database.transaction() as connection:
        assert (
            await (
                await connection.execute("SELECT count(*) AS count FROM hangar.agent_instance")
            ).fetchone()
        )["count"] == 1
        assert (
            await (
                await connection.execute("SELECT count(*) AS count FROM hangar.operation_receipt")
            ).fetchone()
        )["count"] == 1


async def test_wrong_host_identity_stops_before_forwarding_command(creation_job, remote):
    node_id, _ = remote
    calls = []

    def route(request):
        calls.append(request)
        assert request.url.path.endswith("/meta")
        return httpx.Response(200, json=meta(creation_job, uuid4()))

    gateway = NodeGateway(
        creation_job.database, creation_job.settings, transport=httpx.MockTransport(route)
    )
    with pytest.raises(ApiError) as caught:
        await gateway.call(node_id, "POST", "instances", body={}, key="never-forward")
    assert caught.value.body.code == "node_api_mismatch" and len(calls) == 1


async def test_remote_field_errors_are_preserved(creation_job, remote):
    node_id, _ = remote

    def route(request):
        if request.url.path.endswith("/meta"):
            return httpx.Response(200, json=meta(creation_job, node_id))
        return httpx.Response(
            422,
            json={
                "code": "unsupported_setting",
                "message": "Choose a supported effort",
                "fields": [{"path": "effort", "reason": "Unavailable"}],
            },
        )

    commands = InstanceCommands(creation_job.database, creation_job.settings, None)
    commands.gateway = NodeGateway(
        creation_job.database, creation_job.settings, transport=httpx.MockTransport(route)
    )
    status, body = await commands.create(
        creation_job.request.model_copy(update={"node_id": node_id}), "invalid-effort"
    )
    assert status == 422 and body["fields"] == [{"path": "effort", "reason": "Unavailable"}]


async def test_committed_remote_create_replays_when_owner_is_unavailable(creation_job, remote):
    node_id, response_body = remote
    request = creation_job.request.model_copy(update={"node_id": node_id})
    receipt = Receipt(
        creation_job.database,
        request.actor,
        "create_instance",
        "already-created",
        request.model_dump(mode="json"),
    )
    async with creation_job.database.transaction() as connection:
        assert await receipt.begin(connection) is None
        await receipt.finish(connection, 201, response_body)
        await connection.execute(
            "UPDATE hangar.node SET spawning_fenced=true WHERE id=%s", (node_id,)
        )
    commands = InstanceCommands(creation_job.database, creation_job.settings, None)
    assert await commands.create(request, "already-created") == (201, response_body)
    with pytest.raises(ApiError) as caught:
        await commands.create(
            request.model_copy(update={"label": "Different request"}), "already-created"
        )
    assert caught.value.body.code == "idempotency_conflict"
