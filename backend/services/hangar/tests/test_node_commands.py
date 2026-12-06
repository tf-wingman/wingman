"""Admission rechecks expiring probes and commits one membership change per command."""

import asyncio
import base64
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from hangar.agent_registry import node_commands
from hangar.agent_registry.node_commands import AddNode, NodeCommands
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


async def verified_probe(commands):
    _, body = await commands.probe(probe_request(commands), str(uuid4()))
    assert body["state"] == "verified"
    return AddNode(actor={"kind": "commander"}, probe_id=body["probe_id"])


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


async def test_concurrent_add_replays_one_result_and_rechecks_target_once(commands):
    request = await verified_probe(commands)
    first, second = await asyncio.gather(
        commands.add(request, "join", '"membership-1"'),
        commands.add(request, "join", '"membership-1"'),
    )
    assert first == second and first[0] == 201
    assert first[1]["id"] == str(commands.preflight.installed.id)
    assert first[1]["membership_revision"] == 2
    assert first[1]["reachability"] == "reachable"
    assert commands.preflight.calls == 2  # One verification, one commit recheck.
    # Replays bypass the now-stale membership precondition and perform no SSH work.
    assert await commands.add(request, "join", '"membership-1"') == first
    with pytest.raises(ApiError) as caught:
        await commands.add(request, "another-join", '"membership-1"')
    assert caught.value.body.code == "membership_changed"
    with pytest.raises(ApiError) as caught:
        await commands.add(request, "another-join", '"membership-2"')
    assert caught.value.body.code == "duplicate_node"
    async with commands.database.transaction() as connection:
        assert len(await commands.directory.read(connection)) == 2


async def test_expired_probe_does_not_recontact_or_add_node(commands, monkeypatch):
    request = await verified_probe(commands)
    future = datetime.now(UTC) + timedelta(minutes=6)

    class FutureTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return future

    monkeypatch.setattr(node_commands, "datetime", FutureTime)
    with pytest.raises(ApiError) as caught:
        await commands.add(request, "join", '"membership-1"')
    assert caught.value.body.code == "probe_expired" and commands.preflight.calls == 1


@pytest.mark.parametrize("failure", ["identity", "key"])
async def test_changed_target_or_key_never_commits_membership(commands, failure):
    request = await verified_probe(commands)
    if failure == "identity":
        commands.preflight.installed = commands.preflight.installed.model_copy(
            update={"id": uuid4()}
        )
    else:
        commands.preflight.key = HostKey("ssh-ed25519", base64.b64encode(b"changed-key").decode())
    with pytest.raises(ApiError) as caught:
        await commands.add(request, "join", '"membership-1"')
    assert caught.value.body.code == (
        "probe_target_changed" if failure == "identity" else "ssh_key_changed"
    )
    async with commands.database.transaction() as connection:
        assert await commands.directory.membership_revision(connection) == 1
        assert len(await commands.directory.read(connection)) == 1


async def test_ssh_alias_cannot_create_duplicate_canonical_identity(commands):
    request = await verified_probe(commands)
    await commands.add(request, "join", '"membership-1"')
    # A second service ID on another SSH alias still describes the same username@hostname.
    commands.preflight.installed = commands.preflight.installed.model_copy(update={"id": uuid4()})
    _, probe = await commands.probe(
        probe_request(commands).model_copy(update={"host": "other-alias"}), "alias"
    )
    with pytest.raises(ApiError) as caught:
        await commands.add(
            AddNode(actor={"kind": "commander"}, probe_id=probe["probe_id"]),
            "join-alias",
            '"membership-2"',
        )
    assert caught.value.body.code == "duplicate_node"
