"""Admission rechecks expiring probes and commits one membership change per command."""

import base64
from uuid import uuid4

import pytest
from hangar.agent_registry.node_commands import NodeCommands
from hangar.agent_registry.nodes import NodeDirectory
from hangar.agent_registry.preflight import InstalledNode, ProbeRequest
from hangar.agent_registry.ssh import HostKey
from wingman_wire.errors import ApiError
from wingman_wire.settings import Settings


class ControlledPreflight:
    def __init__(self, cluster_id):
        self.key = HostKey("ssh-ed25519", base64.b64encode(b"approved-public-key").decode())
        self.installed = InstalledNode(
            id=uuid4(),
            cluster_id=cluster_id,
            user="owner",
            host="secondary",
            role="secondary",
            api_major=1,
        )
        self.calls = 0

    async def inspect(self, request, *, pinned=None):
        self.calls += 1
        if pinned and pinned != self.key:
            raise ApiError(409, "ssh_key_changed", "Pinned key changed")
        return self.key, self.installed if pinned or request.approved_fingerprint else None


@pytest.fixture
async def commands(hangar_db):
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Main",
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="owner",
        ssh_host="main",
        database={"dsn_env": "WINGMAN_HANGAR_TEST_DSN"},
    )
    directory = NodeDirectory(hangar_db, settings)
    await directory.initialize()
    return NodeCommands(directory, ControlledPreflight(settings.cluster_id))


def probe_request(commands):
    return ProbeRequest(
        actor={"kind": "commander"},
        user="owner",
        host="secondary-alias",
        port=2222,
        identity_ref="fleet",
        https_base="https://secondary/api/v1",
        approved_fingerprint=commands.preflight.key.fingerprint,
    )


async def test_probe_approval_and_key_replay(commands):
    request = probe_request(commands).model_copy(update={"approved_fingerprint": None})
    result = await commands.probe(request, "discovery")
    assert result[1]["state"] == "confirmation_required"
    assert await commands.probe(request, "discovery") == result
    assert commands.preflight.calls == 1
    verified = await commands.probe(probe_request(commands), "approved")
    assert verified[1]["node_identity"]["host"] == "secondary"
    assert await commands.probe(probe_request(commands), "approved") == verified
    with pytest.raises(ApiError) as caught:
        await commands.probe(probe_request(commands), "discovery")
    assert caught.value.body.code == "idempotency_conflict"
