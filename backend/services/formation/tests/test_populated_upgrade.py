"""Upgrade an older populated database without rewriting Task or Conversation history."""

import shutil
from uuid import uuid4

import psycopg
import pytest
import tomlkit
from fastapi.testclient import TestClient
from formation.app import create_app
from hangar.agent_registry.builtins import load_catalog
from psycopg.types.json import Jsonb
from wingman_db import migrate as deployment
from wingman_wire.database import SCHEMA_REVISIONS
from wingman_wire.settings import Settings


@pytest.fixture
def database(empty_database, tmp_path, monkeypatch):
    previous = tmp_path / "previous-release"
    (previous / "migrations").mkdir(parents=True)
    for path in (deployment.sql_directory() / "migrations").glob("*.sql"):
        if path.name < "0039":
            shutil.copy(path, previous / "migrations" / path.name)
    with monkeypatch.context() as old:
        old.setattr(deployment, "sql_directory", lambda: previous)
        deployment.migrate(empty_database)
    # Seed the historical agent records against the Hangar revision on that release.
    monkeypatch.setitem(SCHEMA_REVISIONS, "hangar", 25)
    catalog = load_catalog()
    catalog.groups = [group for group in catalog.groups if group.code != "direct"]
    for template in catalog.templates:
        if "direct" in template.base_groups:
            template.base_groups.remove("direct")
            template.revision -= 1
    monkeypatch.setattr("hangar.agent_registry.seed.load_catalog", lambda: catalog)
    return empty_database


def histories(connection):
    return {
        table: connection.execute(
            "SELECT to_jsonb(t) - 'commander_text' - 'project_request_id' "
            f"FROM {table} t ORDER BY id"
        ).fetchall()
        for table in (
            "formation.project",
            "formation.task",
            "formation.worker_binding",
            "formation.task_role",
            "formation.task_entry",
            "hangar.conversation",
            "hangar.conversation_entry",
            "hangar.agent_instance",
        )
    }


def test_populated_upgrade_preserves_history_and_enables_new_follower_delivery(
    database, project_agents, tmp_path
):
    agents, task_id = project_agents, uuid4()
    payload = {
        "title": "Existing work",
        "description": "Preserve the signed source.",
        "attachments": [],
    }
    with psycopg.connect(database) as connection:
        connection.execute(
            "INSERT INTO formation.project (id,name,workspace,project_manager_id,creator_id) "
            "VALUES (%s,'Previous release',%s,%s,%s)",
            (agents.project_id, str(tmp_path), agents.manager, agents.creator),
        )
        connection.execute(
            "INSERT INTO formation.library (project_id) VALUES (%s)", (agents.project_id,)
        )
        connection.execute(
            "INSERT INTO formation.task "
            "(id,project_id,creator_id,original_payload,effective_payload,latest_sequence) "
            "VALUES (%s,%s,%s,%s,%s,2)",
            (task_id, agents.project_id, agents.manager, Jsonb(payload), Jsonb(payload)),
        )
        binding = connection.execute(
            "INSERT INTO formation.worker_binding "
            "(task_id,agent_id,node_id,agent_label,node_label) "
            "VALUES (%s,%s,%s,'Existing worker','owner@main') RETURNING id",
            (task_id, agents.drone, agents.settings.node_id),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO formation.task_role (task_id,role_id,worker_binding_id) VALUES (%s,1,%s)",
            (task_id, binding),
        )
        connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,to_status_id,payload) "
            "VALUES (%s,1,1,2,%s,1,%s)",
            (task_id, agents.manager, Jsonb(payload)),
        )
        connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,from_status_id,to_status_id,payload) "
            "VALUES (%s,2,11,1,1,1,%s)",
            (task_id, Jsonb({"comment": "An existing appendage.", "attachments": []})),
        )
        conversation = connection.execute(
            "UPDATE hangar.conversation SET latest_sequence=2,latest_at=now() "
            "WHERE instance_id=%s RETURNING id",
            (agents.creator,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO hangar.conversation_entry "
            "(conversation_id,sequence,kind_id,actor_kind_id,text) "
            "VALUES (%s,1,1,1,'Original human wording.'),(%s,2,2,3,'Original final reply.')",
            (conversation, conversation),
        )
        assert connection.execute(
            "SELECT max(revision) FROM formation.schema_revision"
        ).fetchone() == (18,)
        before = histories(connection)
    assert deployment.migrate(database) == [
        "0039_formation_task_follower.sql",
        "0040_formation_task_notice.sql",
        "0041_hangar_antigravity.sql",
        "0042_hangar_shared_chat.sql",
        "0043_hangar_direct_group.sql",
        "0044_hangar_coding_input.sql",
        "0045_hangar_coding_request.sql",
        "0046_formation_project_request.sql",
        "0047_formation_coding_project_launch.sql",
    ]
    with psycopg.connect(database) as connection:
        assert histories(connection) == before
        assert connection.execute("SELECT count(*) FROM formation.task_notice").fetchone() == (0,)
    settings = Settings(
        service="formation",
        deployment_id=uuid4(),
        deployment_label="Upgraded Formation",
        database={"dsn_env": "WINGMAN_FORMATION_TEST_DSN"},
    )
    config = tmp_path / "upgraded.toml"
    config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
    with TestClient(create_app(settings, config)) as client:
        detail = client.get(f"/api/v1/tasks/{task_id}")
        assert detail.status_code == 200 and detail.json()["original_payload"] == payload
        assert (
            client.put(
                f"/api/v1/tasks/{task_id}/followers/{agents.manager}",
                json={"actor": {"kind": "commander"}},
                headers={"Idempotency-Key": "follow"},
            ).status_code
            == 200
        )
        appended = client.post(
            f"/api/v1/tasks/{task_id}/entries",
            headers={"Idempotency-Key": "new-comment"},
            json={
                "actor": {"kind": "commander"},
                "kind": "comment",
                "payload": {"comment": "First update after upgrade.", "attachments": []},
            },
        )
        assert appended.status_code == 201 and appended.json()["sequence"] == 3
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT agent_id,source_sequence FROM formation.task_notice"
        ).fetchall() == [(agents.manager, 3)]
