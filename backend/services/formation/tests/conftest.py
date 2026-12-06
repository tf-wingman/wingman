"""Project tests reserve real registry metadata without invoking a coding tool."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
import tomlkit
from fastapi.testclient import TestClient
from formation.app import create_app
from hangar.agent_registry.nodes import NodeDirectory
from hangar.agent_registry.seed import seed_catalog
from hangar.agent_registry.spawning import SpawnRequest, reserve
from wingman_wire.database import Database
from wingman_wire.settings import Settings


@pytest.fixture
async def project_agents(database, monkeypatch, tmp_path):
    monkeypatch.setenv("WINGMAN_FORMATION_TEST_DSN", database)
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Formation registry fixture",
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="owner",
        ssh_host="main",
        database={"dsn_env": "WINGMAN_FORMATION_TEST_DSN"},
    )
    db = Database(settings)
    await db.open()
    project_id = uuid4()
    try:
        await seed_catalog(db)
        await NodeDirectory(db, settings).initialize()
        async with db.transaction() as connection:
            ids = {}
            for name, code, base in [
                ("creator", "hangar_administrator", 2),
                ("manager", "project_manager", 3),
                ("drone", "backend_developer", 4),
            ]:
                definition = await (
                    await connection.execute(
                        "SELECT t.id AS template_id,r.recommended_harness_id AS harness_id,"
                        "g.group_id "
                        "FROM hangar.agent_template t JOIN hangar.agent_template_revision r "
                        "ON r.template_id=t.id AND r.revision=t.revision "
                        "JOIN hangar.agent_group_revision g ON g.base_group_id=%s WHERE t.code=%s",
                        (base, code),
                    )
                ).fetchone()
                request = SpawnRequest(
                    actor={"kind": "commander"},
                    node_id=settings.node_id,
                    label=name,
                    workspace=str(tmp_path),
                    **definition,
                    project_id=project_id if name == "manager" else None,
                    model="openai/gpt-6.1-terra" if name == "drone" else "openai/gpt-6.1-sol",
                    effort="low",
                )
                instance = await reserve(connection, request, settings)
                ids[name] = instance["instance_id"]
                await connection.execute(
                    "INSERT INTO hangar.thread_binding "
                    "(instance_id,node_id,connector_id,provider_thread_ref) VALUES (%s,%s,1,%s)",
                    (instance["instance_id"], settings.node_id, "native-" + name),
                )
                await connection.execute(
                    "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s",
                    (instance["instance_id"],),
                )
    finally:
        await db.pool.close()
    return SimpleNamespace(
        project_id=project_id,
        settings=settings,
        payload={
            "actor": {"kind": "agent", "id": str(ids["creator"])},
            "project_id": str(project_id),
            "name": "Opening Balance",
            "workspace": str(tmp_path),
            "project_manager_id": str(ids["manager"]),
            "resources": [
                {"kind": "artifact", "label": "Reports", "reference": str(tmp_path / "reports")}
            ],
        },
        **ids,
    )


@pytest.fixture
def formation_client(project_agents, tmp_path):
    settings = Settings(
        service="formation",
        deployment_id=uuid4(),
        deployment_label="Formation project fixture",
        database={"dsn_env": "WINGMAN_FORMATION_TEST_DSN"},
    )
    config = tmp_path / "formation.toml"
    config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
    with TestClient(create_app(settings, config)) as client:
        yield client


@pytest.fixture
def accepted_task(formation_client, project_agents):
    client, agents = formation_client, project_agents
    response = client.post(
        "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "project"}
    )
    assert response.status_code == 201, response.text
    payload = {
        "actor": {"kind": "agent", "id": str(agents.manager)},
        "project_id": str(agents.project_id),
        "creator_id": str(agents.manager),
        "assignee_id": str(agents.drone),
        "tester_id": None,
        "fixer_id": None,
        "related_task_ids": [],
        "payload": {
            "title": "Reconcile",
            "description": "Review the opening balance.",
            "attachments": [],
        },
    }
    response = client.post("/api/v1/tasks", json=payload, headers={"Idempotency-Key": "task"})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def hosting_database(formation_client, project_agents):
    database = Database(project_agents.settings)
    formation_client.portal.call(database.open)
    try:
        yield database
    finally:
        formation_client.portal.call(database.pool.close)
