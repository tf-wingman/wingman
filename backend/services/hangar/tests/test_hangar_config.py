"""Remote Config preserves the owning node's revision, receipt and TOML boundaries."""

import json
import tomllib
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from hangar.agent_registry.gateway import NodeGateway
from hangar.app import create_app
from test_node_api import node_settings
from wingman_wire.models import ConfigPatch


def add_node(database, cluster, node_id, host):
    with psycopg.connect(database) as connection:
        connection.execute(
            "INSERT INTO hangar.node "
            "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
            "VALUES (%s,%s,'owner',%s,2,%s,%s)",
            (node_id, cluster, host, f"https://{host}/hangar/api/v1", host),
        )


def test_remote_config_changes_only_owner_toml_and_drift_marks_unknown_nodes(
    database, tmp_path, monkeypatch
):
    cluster, main_id, secondary_id, unknown_id = [uuid4() for _ in range(4)]
    main = node_settings(tmp_path, monkeypatch, database, cluster, main_id, "main", "main")
    secondary = node_settings(
        tmp_path, monkeypatch, database, cluster, secondary_id, "secondary", "secondary"
    )
    monkeypatch.setattr("hangar.agent_registry.nodes.socket.gethostname", lambda: "main")
    base = "/hangar/api/v1"
    with TestClient(create_app(*main)) as caller:
        add_node(database, cluster, secondary_id, "secondary")
        add_node(database, cluster, unknown_id, "unknown")
        monkeypatch.setattr("hangar.agent_registry.nodes.socket.gethostname", lambda: "secondary")
        with TestClient(create_app(*secondary)) as owner:
            calls = []

            def forward(request):
                calls.append(request)
                path = request.url.path
                if request.url.query:
                    path += "?" + request.url.query.decode()
                response = owner.request(
                    request.method, path, content=request.content, headers=request.headers
                )
                return httpx.Response(
                    response.status_code, json=response.json(), headers=response.headers
                )

            app = caller.app.state.service_app
            app.state.config.gateway = NodeGateway(
                app.state.database, main[0], transport=httpx.MockTransport(forward)
            )
            initial = caller.get(base + "/config", params={"node_id": str(secondary_id)})
            assert initial.status_code == 200, initial.text
            assert initial.json()["target"]["id"] == str(secondary_id)
            assert calls[-1].url.params["node_id"] == str(secondary_id)
            assert "Idempotency-Key" not in calls[-1].headers
            body = {
                "actor": {"kind": "commander"},
                "target": initial.json()["target"],
                "changes": {"commander_handles": {"telegram": "operator"}, "heartbeat_interval": 4},
            }
            headers = {"Idempotency-Key": "owner-config", "If-Match": initial.headers["etag"]}
            changed = caller.patch(base + "/config", json=body, headers=headers)
            assert changed.status_code == 200, changed.text
            assert calls[-1].method == "PATCH"
            assert json.loads(calls[-1].content) == ConfigPatch.model_validate(body).model_dump(
                mode="json"
            )
            assert calls[-1].headers["If-Match"] == headers["If-Match"]
            assert tomllib.loads(secondary[1].read_text())["commander_handles"] == {
                "telegram": "operator"
            }
            assert tomllib.loads(main[1].read_text())["commander_handles"] == {}
            assert main[0].heartbeat_interval == 30 and secondary[0].heartbeat_interval == 4
            stale = caller.patch(
                base + "/config", json=body, headers=headers | {"Idempotency-Key": "stale"}
            )
            assert stale.status_code == 412 and stale.json()["current_revision"] == 2
            before_drift = caller.get(base + "/config", params={"node_id": str(main_id)})
            cached_headers = {"If-None-Match": before_drift.headers["etag"]}
            assert (
                caller.get(
                    base + "/config", params={"node_id": str(main_id)}, headers=cached_headers
                ).status_code
                == 304
            )
            with psycopg.connect(database) as connection:
                connection.execute(
                    "INSERT INTO hangar.node_observation (node_id,reachability_id) VALUES (%s,2)",
                    (secondary_id,),
                )
            changed_drift = caller.get(
                base + "/config", params={"node_id": str(main_id)}, headers=cached_headers
            )
            assert changed_drift.status_code == 200
            assert changed_drift.json()["revision"] == before_drift.json()["revision"]
            assert changed_drift.headers["etag"] != before_drift.headers["etag"]
            drift = changed_drift.json()["drift"]
            assert drift["different"] is True
            assert {row["node"]["id"] for row in drift["observed_nodes"]} == {
                str(main_id),
                str(secondary_id),
            }
            assert drift["unknown_nodes"] == [
                {
                    "node": {"id": str(unknown_id), "label": "owner@unknown"},
                    "reason": "config_not_observed",
                }
            ]

            def unavailable(request):
                raise httpx.ConnectError("Simulated unreachable peer", request=request)

            app.state.config.gateway.transport = httpx.MockTransport(unavailable)
            assert (
                caller.patch(base + "/config", json=body, headers=headers).json() == changed.json()
            )
            unavailable_read = caller.get(base + "/config", params={"node_id": str(secondary_id)})
            assert (
                unavailable_read.status_code == 503
                and unavailable_read.json()["code"] == "node_unreachable"
            )
            with psycopg.connect(database) as connection:
                connection.execute(
                    "INSERT INTO hangar.node_observation (node_id,reachability_id) VALUES (%s,4)",
                    (secondary_id,),
                )
            drift = caller.get(base + "/config", params={"node_id": str(main_id)}).json()["drift"]
            assert drift["different"] is False
            assert any(
                row["node"]["id"] == str(secondary_id) and row["reason"] == "offline"
                for row in drift["unknown_nodes"]
            )
