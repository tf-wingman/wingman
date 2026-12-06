"""A Hangar-owned pool over an isolated shared service database."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from hangar.agent_registry.instances import InstanceDirectory
from hangar.agent_registry.nodes import NodeDirectory
from hangar.agent_registry.seed import seed_catalog
from hangar.agent_registry.spawning import SpawnRequest, reserve
from wingman_wire.database import Database, Receipt
from wingman_wire.models import Actor
from wingman_wire.settings import Settings


@pytest.fixture
async def hangar_db(database, monkeypatch):
    monkeypatch.setenv("WINGMAN_HANGAR_TEST_DSN", database)
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Hangar test",
        database={"dsn_env": "WINGMAN_HANGAR_TEST_DSN"},
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="test",
        ssh_host="test",
    )
    db = Database(settings)
    await db.open()
    try:
        yield db
    finally:
        await db.pool.close()


@pytest.fixture
async def creation_job(hangar_db, tmp_path):
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Creation test",
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="owner",
        ssh_host="main",
        database={"dsn_env": "WINGMAN_HANGAR_TEST_DSN"},
    )
    await seed_catalog(hangar_db)
    await NodeDirectory(hangar_db, settings).initialize()
    async with hangar_db.transaction() as connection:
        selected = await (
            await connection.execute(
                "SELECT t.id AS template_id,r.recommended_harness_id AS harness_id,g.group_id "
                "FROM hangar.agent_template t JOIN hangar.agent_template_revision r "
                "ON r.template_id=t.id AND r.revision=t.revision "
                "JOIN hangar.agent_group_revision g ON g.base_group_id=4 "
                "WHERE t.code='backend_developer'",
            )
        ).fetchone()
        request = SpawnRequest(
            actor={"kind": "commander"},
            node_id=settings.node_id,
            label="Worker",
            **selected,
            workspace=str(tmp_path),
            model="openai/gpt-6.1-terra",
            effort="low",
        )
        receipt = Receipt(
            hangar_db,
            Actor(kind="commander"),
            "create_instance",
            "creation-fixture",
            request.model_dump(mode="json"),
        )
        assert await receipt.begin(connection) is None
        reserved = await reserve(connection, request, settings)
        await connection.execute(
            "INSERT INTO hangar.instance_creation "
            "(instance_id,operation_receipt_id) VALUES (%s,%s)",
            (reserved["instance_id"], receipt.id),
        )
        body = await InstanceDirectory(settings).read(connection, reserved["instance_id"])
        await receipt.finish(connection, 202, body)
    return SimpleNamespace(
        database=hangar_db, settings=settings, request=request, receipt_id=receipt.id, **reserved
    )
