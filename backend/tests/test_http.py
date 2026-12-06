from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from file_store.app import create_app as create_file_store
from formation.app import create_app as create_formation
from hangar.app import create_app as create_hangar
from jsonschema import Draft202012Validator
from wingman_wire.settings import load_settings


@pytest.mark.parametrize(
    "service,factory",
    [
        ("hangar", create_hangar),
        ("formation", create_formation),
        ("file_store", create_file_store),
    ],
)
def test_service_contract_and_config(database, tmp_path, monkeypatch, service, factory):
    monkeypatch.setenv("WINGMAN_HTTP_TEST_DSN", database)
    deployment = uuid4()
    node = uuid4()
    node_settings = (
        f'node_id = "{node}"\ncluster_id = "{uuid4()}"\n'
        'node_role = "main"\nssh_user = "test"\nssh_host = "host"\n'
    )
    path = tmp_path / f"{service}.toml"
    path.write_text(
        f'service = "{service}"\ndeployment_id = "{deployment}"\n'
        'deployment_label = "HTTP test"\npath_prefix = "/wingman"\n'
        'browser_origins = ["https://console.example"]\n'
        + (node_settings if service == "hangar" else "")
        + '[database]\ndsn_env = "WINGMAN_HTTP_TEST_DSN"\n'
    )
    if service == "file_store":
        with path.open("a") as stream:
            stream.write(f'\n[storage]\nbackend="disk"\ndirectory="{tmp_path / "objects"}"\n')
    settings = load_settings(path, service)
    app = factory(settings, path)
    base = "/wingman/api/v1"
    with TestClient(app, base_url="https://service.example") as client:
        assert client.get("/wingman/health/live").status_code == 200
        assert client.get("/wingman/health/ready").status_code == 200
        meta = client.get(base + "/meta").json()
        assert meta["service"] == service
        assert meta["api_major"] == 1
        assert "config" in meta["capabilities"]
        if service == "file_store":
            assert {
                "file_catalog",
                "file_upload",
                "file_preview",
                "file_download",
                "commander",
            } <= set(meta["capabilities"])
        assert meta["deployment"]["id"] == str(deployment)
        schema = client.get(base + "/openapi.json").json()
        for model in schema["components"]["schemas"].values():
            Draft202012Validator.check_schema(model)
        assert schema["components"]["schemas"]["ConfigPatch"]["additionalProperties"] is False
        preflight = client.options(
            base + "/config",
            headers={
                "Origin": "https://console.example",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "content-type,if-match,idempotency-key",
            },
        )
        assert preflight.headers["access-control-allow-origin"] == "https://console.example"
        query = {"node_id": str(node)} if service == "hangar" else {}
        config = client.get(base + "/config", params=query)
        assert config.status_code == 200
        assert (
            client.get(
                base + "/config", params=query, headers={"If-None-Match": config.headers["etag"]}
            ).status_code
            == 304
        )
        secret = next(row for row in config.json()["settings"] if row["type"] == "secret")
        assert "effective" not in secret
        setting = {
            "formation": "dispatch_concurrency",
            "hangar": "heartbeat_interval",
            "file_store": "preview_byte_cap",
        }[service]
        body = {
            "actor": {"kind": "commander"},
            "target": config.json()["target"],
            "changes": {setting: 16},
        }
        headers = {"If-Match": config.headers["etag"], "Idempotency-Key": "http-config"}
        result = client.patch(base + "/config", json=body, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["results"][0]["effective"] == 16
        assert client.patch(base + "/config", json=body, headers=headers).json() == result.json()
        assert client.get(base + "/config", params=query).json()["revision"] == 2
        invalid = client.patch(base + "/config", json=body | {"extra": True}, headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "invalid_fields"
        wrong = body | {"target": {"service": service, "id": str(uuid4())}}
        rejected = client.patch(base + "/config", json=wrong, headers=headers)
        assert rejected.status_code == (409 if service == "hangar" else 422)
        assert rejected.json()["code"] == (
            "node_not_available" if service == "hangar" else "wrong_target"
        )
    # Startup reconciles the same revision after process replacement.
    with TestClient(factory(load_settings(path, service), path)) as client:
        assert client.get(base + "/config", params=query).json()["revision"] == 2


def test_pending_config_and_expired_snapshot_match_published_error_and_response_shapes(
    database, tmp_path, monkeypatch
):
    from wingman_wire import config as config_module

    monkeypatch.setenv("WINGMAN_HTTP_CONTRACT_DSN", database)
    path = tmp_path / "formation.toml"
    path.write_text(
        f'service="formation"\ndeployment_id="{uuid4()}"\ndeployment_label="Contract"\n'
        '[database]\ndsn_env="WINGMAN_HTTP_CONTRACT_DSN"\n'
    )
    settings = load_settings(path, "formation")
    original = config_module.write_toml

    def fail_accepted_change(target, changes):
        if changes.get("dispatch_concurrency") == 12:
            raise OSError("Injected config application failure")
        return original(target, changes)

    with TestClient(create_formation(settings, path)) as client:
        schema = client.get("/api/v1/openapi.json").json()
        current = client.get("/api/v1/config")
        body = {
            "actor": {"kind": "commander"},
            "target": current.json()["target"],
            "changes": {"dispatch_concurrency": 12},
        }
        headers = {"Idempotency-Key": "durable-config", "If-Match": current.headers["etag"]}
        with monkeypatch.context() as failure:
            failure.setattr(config_module, "write_toml", fail_accepted_change)
            pending = client.patch("/api/v1/config", json=body, headers=headers)
        assert pending.status_code == 202, pending.text
        response_schema = schema["paths"]["/api/v1/config"]["patch"]["responses"]["202"]["content"][
            "application/json"
        ]["schema"]
        Draft202012Validator(schema | response_schema).validate(pending.json())
        assert pending.json()["state"] == "pending" and pending.json()["keys"] == [
            "dispatch_concurrency"
        ]
        assert settings.dispatch_concurrency == 8
        recovered = client.patch("/api/v1/config", json=body, headers=headers)
        assert recovered.status_code == 200 and settings.dispatch_concurrency == 12
        expired = client.get("/api/v1/tasks", params={"snapshot": str(uuid4())})
        assert expired.status_code == 410
        error_schema = schema["paths"]["/api/v1/tasks"]["get"]["responses"]["410"]["content"][
            "application/json"
        ]["schema"]
        Draft202012Validator(schema | error_schema).validate(expired.json())
