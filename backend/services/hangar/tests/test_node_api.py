"""Node reads use the same cluster records on Main and Secondary."""

import base64
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from hangar.agent_registry.preflight import InstalledNode
from hangar.agent_registry.ssh import HostKey
from hangar.app import create_app
from wingman_wire.settings import load_settings


def node_settings(tmp_path, monkeypatch, database, cluster_id, node_id, role, host):
    monkeypatch.setenv("WINGMAN_NODE_API_TEST_DSN", database)
    config = tmp_path / f"{host}.toml"
    config.write_text(
        f'service="hangar"\ndeployment_id="{uuid4()}"\ndeployment_label="Node test"\n'
        f'node_id="{node_id}"\ncluster_id="{cluster_id}"\nnode_role="{role}"\n'
        f'ssh_user="owner"\nssh_host="{host}"\nhttps_base="https://{host}/hangar/api/v1"\n'
        'path_prefix="/hangar"\n[database]\ndsn_env="WINGMAN_NODE_API_TEST_DSN"\n'
    )
    return load_settings(config, "hangar"), config


def test_directory_from_either_member_and_conditionals(database, tmp_path, monkeypatch):
    monkeypatch.setattr("hangar.agent_registry.nodes.socket.gethostname", lambda: "main")
    cluster_id, main_id, secondary_id = uuid4(), uuid4(), uuid4()
    main = node_settings(tmp_path, monkeypatch, database, cluster_id, main_id, "main", "main")
    secondary = node_settings(
        tmp_path, monkeypatch, database, cluster_id, secondary_id, "secondary", "secondary"
    )
    base = "/hangar/api/v1/nodes"
    with TestClient(create_app(*main)) as client:
        first = client.get(base)
        assert first.status_code == 200 and first.json()["membership_revision"] == 1
        assert [row["id"] for row in first.json()["items"]] == [str(main_id)]
        with psycopg.connect(database) as connection:
            # Joining is covered separately through the SSH-probe command path.
            connection.execute(
                "INSERT INTO hangar.node "
                "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
                "VALUES (%s,%s,'owner','secondary',2,'https://secondary/hangar/api/v1','secondary')",
                (secondary_id, cluster_id),
            )
            connection.execute(
                "UPDATE hangar.cluster SET membership_revision=2 WHERE id=%s", (cluster_id,)
            )
        page = client.get(base, params={"limit": 1}).json()
        last = client.get(base, params={"limit": 1, "cursor": page["next_cursor"]}).json()
        assert page["membership_revision"] == last["membership_revision"] == 2
        assert last["snapshot"] == page["snapshot"]
        detail = client.get(f"{base}/{secondary_id}")
        assert (
            client.get(
                f"{base}/{secondary_id}", headers={"If-None-Match": detail.headers["etag"]}
            ).status_code
            == 304
        )
        assert client.get(base + f"/{uuid4()}").status_code == 404
        assert client.get(base + "?unexpected=value").status_code == 422
        expected = client.get(base).json()["items"]
    monkeypatch.setattr("hangar.agent_registry.nodes.socket.gethostname", lambda: "secondary")
    with TestClient(create_app(*secondary)) as client:
        assert client.get(base).json()["items"] == expected
        assert client.get(f"{base}/{main_id}").json()["role"] == "main"


def test_probe_command_contract_and_receipt(database, tmp_path, monkeypatch):
    settings, config = node_settings(
        tmp_path, monkeypatch, database, uuid4(), uuid4(), "main", "main"
    )
    app = create_app(settings, config)
    key = HostKey("ssh-ed25519", base64.b64encode(b"public-key").decode())

    class Discovery:
        calls = 0

        async def inspect(self, *args, **kwargs):
            self.calls += 1
            return key, None

    discovery = Discovery()
    with TestClient(app) as client:
        app.state.service_app.state.node_commands.preflight = discovery
        payload = {
            "actor": {"kind": "commander"},
            "user": "owner",
            "host": "secondary",
            "port": 22,
            "identity_ref": "fleet",
            "https_base": "https://secondary/api/v1",
        }
        endpoint = "/hangar/api/v1/node-probes"
        headers = {"Idempotency-Key": "probe-first"}
        response = client.post(endpoint, json=payload, headers=headers)
        assert response.status_code == 200 and response.json() == {
            "state": "confirmation_required",
            "fingerprint": key.fingerprint,
        }
        assert client.post(endpoint, json=payload, headers=headers).json() == response.json()
        assert discovery.calls == 1
        assert client.post(endpoint, json=payload).status_code == 422
        payload["approved_fingerprint"] = key.fingerprint
        assert client.post(endpoint, json=payload, headers=headers).status_code == 409
        schema = client.get("/hangar/api/v1/openapi.json").json()
        assert (
            "oneOf"
            in schema["paths"]["/api/v1/node-probes"]["post"]["responses"]["200"]["content"][
                "application/json"
            ]["schema"]
        )


def test_admission_uses_directory_membership_token(database, tmp_path, monkeypatch):
    settings, config = node_settings(
        tmp_path, monkeypatch, database, uuid4(), uuid4(), "main", "main"
    )
    app = create_app(settings, config)
    key = HostKey("ssh-ed25519", base64.b64encode(b"public-key").decode())
    installed = InstalledNode(
        id=uuid4(),
        cluster_id=settings.cluster_id,
        user="owner",
        host="secondary",
        role="secondary",
        api_major=1,
    )

    class Verified:
        calls = 0

        async def inspect(self, *args, **kwargs):
            self.calls += 1
            return key, installed

    verifier = Verified()
    base = "/hangar/api/v1"
    with TestClient(app) as client:
        app.state.service_app.state.node_commands.preflight = verifier
        token = client.get(base + "/nodes").json()["membership_etag"]
        probe = client.post(
            base + "/node-probes",
            json={
                "actor": {"kind": "commander"},
                "user": "owner",
                "host": "ssh-alias",
                "port": 2222,
                "identity_ref": "fleet",
                "https_base": "https://secondary/hangar/api/v1",
                "approved_fingerprint": key.fingerprint,
            },
            headers={"Idempotency-Key": "probe"},
        )
        assert probe.status_code == 200
        payload = {"actor": {"kind": "commander"}, "probe_id": probe.json()["probe_id"]}
        headers = {"Idempotency-Key": "add", "If-Match": token}
        response = client.post(base + "/nodes", json=payload, headers=headers)
        assert response.status_code == 201, response.text
        assert response.json()["ssh"]["host"] == "ssh-alias"
        assert client.post(base + "/nodes", json=payload, headers=headers).json() == response.json()
        assert verifier.calls == 2
        assert client.get(base + "/nodes").json()["membership_etag"] != '"membership-1"'
