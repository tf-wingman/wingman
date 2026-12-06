"""Approval precedes credentials; SSH and HTTPS must describe the same node."""

import base64
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from hangar.agent_registry.preflight import InstalledNode, NodePreflight, ProbeRequest
from hangar.agent_registry.ssh import HostKey
from wingman_wire.errors import ApiError
from wingman_wire.settings import Settings


class FakeSSH:
    def __init__(self):
        self.key = HostKey("ssh-ed25519", base64.b64encode(b"host-public-key").decode())
        self.authenticated = 0

    async def scan(self, *args):
        return [self.key]

    async def identity(self, *args):
        self.authenticated += 1
        return "owner", "canonical-secondary"


@pytest.fixture
def setup(tmp_path):
    cluster_id = uuid4()
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Main",
        node_id=uuid4(),
        cluster_id=cluster_id,
        node_role="main",
        ssh_user="owner",
        ssh_host="main",
        database={"dsn_env": "UNUSED"},
        ssh_identities={"fleet": tmp_path / "private-managed-key"},
    )
    installed = InstalledNode(
        id=uuid4(),
        cluster_id=cluster_id,
        user="owner",
        host="canonical-secondary",
        role="secondary",
        api_major=1,
    )
    request = ProbeRequest(
        actor={"kind": "commander"},
        user="owner",
        host="secondary-alias",
        port=2222,
        identity_ref="fleet",
        https_base="https://secondary/remote/api/v1",
    )
    return settings, installed, request


def transport(installed, *, service="hangar", major=1, status=200):
    def handle(request):
        assert str(request.url).startswith("https://secondary/remote/api/v1/")
        if request.url.path.endswith("/meta"):
            return httpx.Response(
                status,
                json={
                    "service": service,
                    "deployment": {"id": str(uuid4()), "label": "Secondary"},
                    "api_major": major,
                    "server_time": datetime.now(UTC).isoformat(),
                    "capabilities": [],
                    "public_web_bases": {},
                    "node": {"id": str(installed.id), "label": "owner@secondary"},
                    "cluster": {"id": str(installed.cluster_id), "label": "Cluster"},
                },
            )
        assert request.url.path.endswith("/node-identity")
        return httpx.Response(200, json=installed.model_dump(mode="json"))

    return httpx.MockTransport(handle)


async def test_first_contact_returns_fingerprint_without_authentication(setup):
    settings, installed, request = setup
    ssh = FakeSSH()
    preflight = NodePreflight(settings, ssh=ssh, http_transport=transport(installed))
    key, node = await preflight.inspect(request)
    assert node is None and key == ssh.key and ssh.authenticated == 0
    approved = request.model_copy(update={"approved_fingerprint": key.fingerprint})
    key, node = await preflight.inspect(approved)
    assert node == installed and ssh.authenticated == 1
    assert node.host != "secondary-alias"  # An SSH alias is distinct from canonical host identity.


async def test_changed_key_cannot_be_approved_around_existing_pin(setup):
    settings, installed, request = setup
    ssh = FakeSSH()
    preflight = NodePreflight(settings, ssh=ssh, http_transport=transport(installed))
    old = HostKey("ssh-ed25519", base64.b64encode(b"old-host-key").decode())
    with pytest.raises(ApiError) as caught:
        await preflight.inspect(
            request.model_copy(update={"approved_fingerprint": ssh.key.fingerprint}), pinned=old
        )
    assert caught.value.body.code == "ssh_key_changed" and ssh.authenticated == 0


@pytest.mark.parametrize(
    "change,service,major,expected",
    [
        ({"host": "different-host"}, "hangar", 1, "node_identity_mismatch"),
        ({"cluster_id": uuid4()}, "hangar", 1, "node_cluster_mismatch"),
        ({"role": "main"}, "hangar", 1, "node_role_mismatch"),
        ({}, "formation", 1, "node_api_mismatch"),
        ({}, "hangar", 2, "node_api_mismatch"),
    ],
)
async def test_wrong_installed_identity_is_specific(setup, change, service, major, expected):
    settings, installed, request = setup
    ssh = FakeSSH()
    installed = installed.model_copy(update=change)
    preflight = NodePreflight(
        settings, ssh=ssh, http_transport=transport(installed, service=service, major=major)
    )
    with pytest.raises(ApiError) as caught:
        await preflight.inspect(request, pinned=ssh.key)
    assert caught.value.body.code == expected
