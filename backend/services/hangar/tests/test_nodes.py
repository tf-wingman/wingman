"""Shared directory, bootstrap fencing and timestamped reachability."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from hangar.agent_registry.nodes import NodeDirectory
from wingman_wire.settings import Settings


async def test_main_bootstrap_is_idempotent_and_secondary_does_not_self_admit(hangar_db):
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
        https_base="https://main/prefix/api/v1",
    )
    main = NodeDirectory(hangar_db, settings)
    await main.initialize()
    await main.initialize()
    secondary_settings = settings.model_copy(
        update={"node_id": uuid4(), "node_role": "secondary", "ssh_host": "secondary"}
    )
    secondary = NodeDirectory(hangar_db, secondary_settings)
    await secondary.initialize()
    async with hangar_db.transaction() as connection:
        assert await main.read(connection) == await secondary.read(connection)
        directory = await main.read(connection)
        assert len(directory) == 1 and directory[0]["membership_revision"] == 1
        assert directory[0]["https_base"] == "https://main/prefix/api/v1"
        assert directory[0]["reachability"] == "never_seen"
        assert directory[0]["blockers"][0]["kind"] == "main"
    other_main = NodeDirectory(hangar_db, settings.model_copy(update={"node_id": uuid4()}))
    with pytest.raises(RuntimeError, match="different Main"):
        await other_main.initialize()
    wrong_identity = NodeDirectory(hangar_db, settings.model_copy(update={"ssh_user": "other"}))
    with pytest.raises(RuntimeError, match="identity conflicts"):
        await wrong_identity.initialize()


async def test_reachability_keeps_original_observation_when_stale(hangar_db):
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
        heartbeat_interval=10,
    )
    directory = NodeDirectory(hangar_db, settings)
    await directory.initialize()
    at = datetime.now(UTC)
    async with hangar_db.transaction() as connection:
        await connection.execute(
            "INSERT INTO hangar.node_observation (node_id,reachability_id,observed_at) "
            "VALUES (%s,2,%s)",
            (settings.node_id, at),
        )
        for offset, state in [(0, "reachable"), (21, "stale"), (41, "offline")]:
            node = await directory.read(
                connection, settings.node_id, now=at + timedelta(seconds=offset)
            )
            assert node["reachability"] == state
            assert datetime.fromisoformat(node["observed_at"]) == at
