"""Catalog administration preserves historical bindings and blocks unsafe retirement."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from hangar.agent_registry.spawning import SpawnRequest, reserve
from hangar.app import create_app
from psycopg.types.json import Jsonb
from wingman_wire.settings import load_settings


@pytest.fixture
def catalog_client(database, tmp_path, monkeypatch):
    monkeypatch.setenv("WINGMAN_CATALOG_WRITE_DSN", database)
    config = tmp_path / "hangar.toml"
    config.write_text(
        f'service="hangar"\ndeployment_id="{uuid4()}"\ndeployment_label="Catalog commands"\n'
        f'node_id="{uuid4()}"\ncluster_id="{uuid4()}"\nnode_role="main"\n'
        'ssh_user="owner"\nssh_host="main"\n'
        '[database]\ndsn_env="WINGMAN_CATALOG_WRITE_DSN"\n'
    )
    settings = load_settings(config, "hangar")
    with TestClient(create_app(settings, config)) as client:
        with psycopg.connect(database) as connection:
            connection.execute(
                "INSERT INTO hangar.connector_observation "
                "(node_id,connector_id,supported_settings,capabilities) VALUES (%s,1,%s,'{}')",
                (
                    settings.node_id,
                    Jsonb([{"model": "openai/gpt-6.1-terra", "efforts": ["low", "medium"]}]),
                ),
            )
        yield client, settings


def builtin(client, collection):
    rows = client.get(f"/api/v1/{collection}").json()["items"]
    if collection == "groups":
        return next(row for row in rows if row["base_group"] == "drone")
    return next(row for row in rows if row["name"] == "Backend Developer")


def clone(client, collection, source, *, key="clone", name="Custom definition"):
    overrides = {"name": name}
    if collection == "harnesses":
        overrides.update(default_model="openai/gpt-6.1-terra", default_effort="low")
    return client.post(
        f"/api/v1/{collection}/{source['id']}/clones",
        json={
            "actor": {"kind": "commander"},
            "source_revision": source["revision"],
            "overrides": overrides,
        },
        headers={"Idempotency-Key": key},
    )


@pytest.mark.parametrize("collection", ["groups", "harnesses"])
def test_clone_edit_replay_retirement_and_historical_inspection(
    catalog_client, database, collection
):
    client, _ = catalog_client
    source = builtin(client, collection)
    created = clone(client, collection, source)
    assert created.status_code == 201, created.text
    custom = created.json()
    assert custom["origin"] == "custom" and custom["id"] != source["id"]
    assert custom["source_id"] == source["id"] and custom["source_revision"] == source["revision"]
    assert custom["revision"] == 1
    replay = clone(client, collection, source)
    assert replay.status_code == 201 and replay.json() == custom
    route = f"/api/v1/{collection}/{custom['id']}"
    patch = {
        "actor": {"kind": "commander"},
        "changes": {"description": "Future instances use this description", "name": "Changed"},
    }
    headers = {"Idempotency-Key": "edit", "If-Match": created.headers["etag"]}
    edited = client.patch(route, json=patch, headers=headers)
    assert edited.status_code == 200, edited.text
    assert edited.json()["revision"] == 2 and edited.json()["name"] == "Changed"
    assert client.patch(route, json=patch, headers=headers).json() == edited.json()
    stale = client.patch(route, json=patch, headers=headers | {"Idempotency-Key": "stale"})
    assert stale.status_code == 412 and stale.json()["current_revision"] == 2
    removed = client.request(
        "DELETE",
        route,
        json={"actor": {"kind": "commander"}},
        headers={"Idempotency-Key": "remove", "If-Match": edited.headers["etag"]},
    )
    assert removed.status_code == 200 and removed.json()["retired_at"], removed.text
    assert custom["id"] not in {
        row["id"] for row in client.get(f"/api/v1/{collection}").json()["items"]
    }
    retired_at = datetime.fromisoformat(removed.json()["retired_at"])
    inspected_at = datetime.fromisoformat(client.get(route).json()["retired_at"])
    assert inspected_at == retired_at
    assert inspected_at.utcoffset() == retired_at.utcoffset() == timedelta(0)
    with psycopg.connect(database) as connection:
        table, owner = (
            ("agent_group_revision", "group_id")
            if collection == "groups"
            else ("harness_profile_revision", "harness_id")
        )
        rows = connection.execute(
            psycopg.sql.SQL("SELECT revision,name FROM {} WHERE {}=%s ORDER BY revision").format(
                psycopg.sql.Identifier("hangar", table), psycopg.sql.Identifier(owner)
            ),
            (custom["id"],),
        ).fetchall()
        assert rows == [(1, "Custom definition"), (2, "Changed")]
    fresh = clone(client, collection, source, key="reused-name", name="Changed")
    assert fresh.status_code == 201 and fresh.json()["id"] != custom["id"]


@pytest.mark.parametrize("collection", ["groups", "harnesses"])
def test_validation_and_built_in_protection(catalog_client, collection):
    client, _ = catalog_client
    source = builtin(client, collection)
    route = f"/api/v1/{collection}/{source['id']}"
    current = client.get(route)
    headers = {"Idempotency-Key": "protected", "If-Match": current.headers["etag"]}
    actor = {"kind": "commander"}
    assert (
        client.patch(
            route, json={"actor": actor, "changes": {"name": "No"}}, headers=headers
        ).status_code
        == 409
    )
    assert (
        client.request("DELETE", route, json={"actor": actor}, headers=headers).status_code == 409
    )
    assert clone(client, collection, source).status_code == 201
    duplicate = clone(client, collection, source, key="duplicate")
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "definition_name_exists"
    conflict = clone(client, collection, source, name="Different")
    assert conflict.status_code == 409 and conflict.json()["code"] == "idempotency_conflict"
    wrong_revision = client.post(
        route + "/clones",
        json={"actor": actor, "source_revision": 9, "overrides": {"name": "Wrong revision"}},
        headers={"Idempotency-Key": "wrong-revision"},
    )
    assert wrong_revision.status_code == 412
    for changes in (
        {},
        {"name": None},
        {"name": "  "},
        {"compatible_template_ids": []},
        {"invented": "field"},
    ):
        assert (
            client.patch(
                route, json={"actor": actor, "changes": changes}, headers=headers
            ).status_code
            == 422
        )
    fields = (
        ("name", "description", "base_group", "compatible_template_ids")
        if collection == "groups"
        else (
            "name",
            "description",
            "connector",
            "instructions",
            "default_model",
            "default_effort",
            "compatible_template_ids",
        )
    )
    definition = {key: source[key] for key in fields}
    definition["name"] = "Added directly"
    if collection == "harnesses":
        definition.update(default_model="openai/gpt-6.1-terra", default_effort="low")
    response = client.post(
        f"/api/v1/{collection}",
        json={"actor": actor, "definition": definition},
        headers={"Idempotency-Key": "add"},
    )
    assert response.status_code == 201 and response.json()["source_id"] is None, response.text
    definition["name"] = "Invalid template"
    definition["compatible_template_ids"] = [str(uuid4())]
    assert (
        client.post(
            f"/api/v1/{collection}",
            json={"actor": actor, "definition": definition},
            headers={"Idempotency-Key": "unknown-template"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/{collection}",
            json={"actor": {"kind": "system"}, "definition": definition},
            headers={"Idempotency-Key": "system"},
        ).status_code
        == 422
    )


def test_group_compatibility_and_harness_capabilities(catalog_client):
    client, _ = catalog_client
    group = builtin(client, "groups")
    bad_group = client.post(
        f"/api/v1/groups/{group['id']}/clones",
        json={
            "actor": {"kind": "commander"},
            "source_revision": 1,
            "overrides": {"name": "Incompatible", "base_group": "coordinator"},
        },
        headers={"Idempotency-Key": "incompatible"},
    )
    assert bad_group.status_code == 422 and bad_group.json()["code"] == "incompatible_template"
    source = builtin(client, "harnesses")
    for index, overrides in enumerate(
        [
            {"default_model": "nonexistent"},
            {"default_model": "openai/gpt-6.1-terra", "default_effort": "nonexistent"},
            {"connector": "claude_code"},
        ]
    ):
        failed = client.post(
            f"/api/v1/harnesses/{source['id']}/clones",
            json={
                "actor": {"kind": "commander"},
                "source_revision": source["revision"],
                "overrides": {"name": "Invalid settings", **overrides},
            },
            headers={"Idempotency-Key": f"bad-settings-{index}"},
        )
        assert failed.status_code == 422 and failed.json()["fields"], failed.text


def test_save_unimplemented_connectors_from_packaged_catalog(catalog_client):
    client, _ = catalog_client
    tools = {tool["connector"]: tool for tool in client.get("/api/v1/coding-tools").json()}
    assert set(tools) == {"opencode", "codex", "claude_code", "antigravity"}
    source = builtin(client, "harnesses")
    created = clone(client, "harnesses", source)
    route = f"/api/v1/harnesses/{created.json()['id']}"
    for revision, connector in enumerate(("claude_code", "antigravity", "codex"), start=2):
        model = tools[connector]["models"][0]
        created = client.patch(
            route,
            json={
                "actor": {"kind": "commander"},
                "changes": {
                    "connector": connector,
                    "default_model": model["model"],
                    "default_effort": model["efforts"][0],
                },
            },
            headers={"Idempotency-Key": connector, "If-Match": created.headers["etag"]},
        )
        assert created.status_code == 200, created.text
        assert created.json()["connector"] == connector
        assert created.json()["revision"] == revision
        assert created.json()["capabilities"] == {}


def test_in_use_profile_edits_bind_only_future_instances(catalog_client, tmp_path, database):
    client, settings = catalog_client
    group = clone(client, "groups", builtin(client, "groups")).json()
    profile = clone(client, "harnesses", builtin(client, "harnesses"), name="Runtime").json()
    template_id = profile["compatible_template_ids"][0]

    async def spawn(label):
        async with client.app.state.database.transaction() as connection:
            return await reserve(
                connection,
                SpawnRequest(
                    actor={"kind": "commander"},
                    node_id=settings.node_id,
                    label=label,
                    group_id=group["id"],
                    template_id=template_id,
                    harness_id=profile["id"],
                    workspace=str(tmp_path),
                ),
                settings,
            )

    first = client.portal.call(spawn, "First")
    for collection, item in (("groups", group), ("harnesses", profile)):
        route = f"/api/v1/{collection}/{item['id']}"
        before = client.get(route)
        assert before.json()["live_usage"] == 1
        removal = client.request(
            "DELETE",
            route,
            json={"actor": {"kind": "commander"}},
            headers={
                "Idempotency-Key": f"blocked-{collection}",
                "If-Match": before.headers["etag"],
            },
        )
        assert removal.status_code == 409 and removal.json()["blockers"][0]["id"] == str(
            first["instance_id"]
        )
        changes = {"name": f"New {collection}", "description": "For future bindings"}
        if collection == "harnesses":
            changes.update(
                connector="codex",
                instructions="Additional runtime instruction",
                default_model="gpt-6.2-sol",
                default_effort="medium",
            )
        edited = client.patch(
            route,
            json={"actor": {"kind": "commander"}, "changes": changes},
            headers={"Idempotency-Key": f"change-{collection}", "If-Match": before.headers["etag"]},
        )
        assert edited.status_code == 200, edited.text
    second = client.portal.call(spawn, "Second")
    old = client.get(f"/api/v1/instances/{first['instance_id']}").json()
    new = client.get(f"/api/v1/instances/{second['instance_id']}").json()
    assert old["bound_revisions"] == {"group": 1, "template": 1, "harness": 1}
    assert new["bound_revisions"] == {"group": 2, "template": 1, "harness": 2}
    assert old["connector"] == "opencode" and new["connector"] == "codex"
    assert old["model"] == "openai/gpt-6.1-terra" and new["model"] == "gpt-6.2-sol"
    assert old["effort"] == "low" and new["effort"] == "medium"
    assert old["harness"]["label"] == "Runtime" and new["harness"]["label"] == "New harnesses"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT instructions FROM hangar.harness_profile_revision WHERE harness_id=%s "
            "ORDER BY revision",
            (UUID(profile["id"]),),
        ).fetchall() == [("",), ("Additional runtime instruction",)]
