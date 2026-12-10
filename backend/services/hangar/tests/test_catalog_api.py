"""The ordinary Hangar entry point seeds and serves the shared definition directory."""

from uuid import uuid4

from fastapi.testclient import TestClient
from hangar.app import create_app
from wingman_wire.settings import load_settings


def test_catalog_pages_and_item_conditionals_through_a_deployment_prefix(
    database, tmp_path, monkeypatch
):
    monkeypatch.setenv("WINGMAN_CATALOG_HTTP_DSN", database)
    config = tmp_path / "hangar.toml"
    config.write_text(
        f'service="hangar"\ndeployment_id="{uuid4()}"\ndeployment_label="Catalog test"\n'
        f'node_id="{uuid4()}"\ncluster_id="{uuid4()}"\nnode_role="main"\n'
        'ssh_user="test"\nssh_host="test"\npath_prefix="/hangar"\n'
        '[database]\ndsn_env="WINGMAN_CATALOG_HTTP_DSN"\n'
    )
    settings = load_settings(config, "hangar")
    base = "/hangar/api/v1"
    with TestClient(create_app(settings, config)) as client:
        assert "catalog_read" in client.get(base + "/meta").json()["capabilities"]
        first = client.get(base + "/templates?limit=2")
        assert first.status_code == 200
        seen = first.json()["items"]
        snapshot = first.json()["snapshot"]
        cursor = first.json()["next_cursor"]
        while cursor:
            page = client.get(base + "/templates", params={"limit": 2, "cursor": cursor})
            assert page.status_code == 200, page.text
            assert page.json()["snapshot"] == snapshot
            seen += page.json()["items"]
            cursor = page.json()["next_cursor"]
        assert len(seen) == 11 and len({row["id"] for row in seen}) == 11
        for template in seen:
            assert template["recommended_profile"]["id"]
            assert template["compatible_groups"]
            assert template["instructions"] and template["skill_setup"]
            detail = client.get(base + "/templates/" + template["id"])
            assert detail.json() == template
            cached = client.get(
                base + "/templates/" + template["id"],
                headers={"If-None-Match": detail.headers["etag"]},
            )
            assert cached.status_code == 304 and not cached.content
        groups = client.get(base + "/groups").json()["items"]
        assert len(groups) == 5
        direct = next(group for group in groups if group["base_group"] == "direct")
        assert not direct["worker_eligible"] and len(direct["compatible_template_ids"]) == 5
        drones = next(group for group in groups if group["base_group"] == "drone")
        assert drones["worker_eligible"] and len(drones["compatible_template_ids"]) == 9
        assert all(group["origin"] == "built_in" for group in groups)
        profiles = client.get(base + "/harnesses").json()["items"]
        codex = [profile for profile in profiles if profile["connector"] == "codex"]
        assert len(profiles) == 12 and len(codex) == 1
        assert codex[0]["compatible_template_ids"] == direct["compatible_template_ids"]
        tools = client.get(base + "/coding-tools", params={"node_id": str(settings.node_id)})
        assert tools.status_code == 200
        assert {tool["connector"] for tool in tools.json()} >= {"opencode", "codex"}
        assert client.get(base + f"/coding-tools?node_id={uuid4()}").status_code == 404
        assert client.get(base + f"/groups/{uuid4()}").status_code == 404
        assert client.get(base + "/groups?limit=101").status_code == 422
        assert client.get(base + "/groups?undeclared_filter=value").status_code == 422
        assert (
            client.get(base + "/groups", params={"cursor": first.json()["next_cursor"]}).status_code
            == 422
        )
    with TestClient(create_app(settings, config)) as client:
        assert [row["id"] for row in client.get(base + "/templates").json()["items"]] == [
            row["id"] for row in seen
        ]
