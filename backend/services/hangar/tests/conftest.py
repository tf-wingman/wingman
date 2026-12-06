"""A Hangar-owned pool over an isolated shared service database."""

from uuid import uuid4

import pytest
from wingman_wire.database import Database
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
