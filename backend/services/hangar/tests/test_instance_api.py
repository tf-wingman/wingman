"""Instance inspection keeps bound labels and snapshot pages after later changes."""

import os
import time
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from hangar.app import create_app
from wingman_wire.settings import load_settings


def test_instance_pages_filters_and_historical_binding(database, tmp_path, monkeypatch):
    monkeypatch.setenv("WINGMAN_INSTANCE_API_DSN", database)
    node_id, cluster_id = uuid4(), uuid4()
    config = tmp_path / "hangar.toml"
    config.write_text(
        f'service="hangar"\ndeployment_id="{uuid4()}"\ndeployment_label="Instance test"\n'
        f'node_id="{node_id}"\ncluster_id="{cluster_id}"\nnode_role="main"\n'
        'ssh_user="owner"\nssh_host="main"\n[database]\ndsn_env="WINGMAN_INSTANCE_API_DSN"\n'
    )
    settings = load_settings(config, "hangar")
    with TestClient(create_app(settings, config)) as client:
        with psycopg.connect(database) as connection:
            (
                group_id,
                group_revision,
                template_id,
                template_revision,
                harness_id,
                harness_revision,
            ) = connection.execute(
                "SELECT g.group_id,g.id,t.template_id,t.id,h.harness_id,h.id "
                "FROM hangar.agent_template a JOIN hangar.agent_template_revision t "
                "ON t.template_id=a.id AND t.revision=a.revision "
                "JOIN hangar.agent_group_revision g ON g.base_group_id=4 "
                "JOIN hangar.harness_profile p ON p.id=t.recommended_harness_id "
                "JOIN hangar.harness_profile_revision h "
                "ON h.harness_id=p.id AND h.revision=p.revision "
                "WHERE a.code='backend_developer'"
            ).fetchone()
            ids = []
            for status in (2, 2, 5, 6):
                instance_id = connection.execute(
                    "INSERT INTO hangar.agent_instance "
                    "(cluster_id,node_id,label,group_revision_id,template_revision_id,harness_revision_id,"
                    "base_group_id,workspace,model,effort,status_id,ended_at,end_reason) "
                    "VALUES (%s,%s,'Repeated label',%s,%s,%s,4,'/tmp/instance-test',"
                    "'openai/gpt-6.1-terra','low',%s,CASE WHEN %s=6 THEN now() END,"
                    "CASE WHEN %s=6 THEN 'thread_lost' END) RETURNING id",
                    (
                        cluster_id,
                        node_id,
                        group_revision,
                        template_revision,
                        harness_revision,
                        status,
                        status,
                        status,
                    ),
                ).fetchone()[0]
                connection.execute(
                    "INSERT INTO hangar.conversation (instance_id) VALUES (%s)", (instance_id,)
                )
                connection.execute(
                    "INSERT INTO hangar.thread_binding "
                    "(instance_id,node_id,connector_id,provider_thread_ref) "
                    "VALUES (%s,%s,1,%s)",
                    (instance_id, node_id, f"native-{instance_id}"),
                )
                ids.append(str(instance_id))
        base = "/api/v1/instances"
        first = client.get(base, params={"limit": 2})
        assert first.status_code == 200, first.text
        body = first.json()
        assert len(body["items"]) == 2 and body["next_cursor"]
        ended = client.get(base + "/" + ids[-1])
        assert ended.json()["status"] == "ended" and ended.json()["conversation_id"]
        assert ended.json()["thread_ref"] == f"native-{ids[-1]}"
        assert ended.json()["bound_revisions"] == {"group": 1, "template": 1, "harness": 2}
        assert (
            client.get(
                base + "/" + ids[-1], headers={"If-None-Match": ended.headers["etag"]}
            ).status_code
            == 304
        )
        for filters, total in [
            ({"status": "idle"}, 2),
            ({"status": "ended"}, 1),
            ({"lifecycle": "open"}, 3),
            ({"lifecycle": "ended"}, 1),
            ({"node_id": str(node_id)}, 4),
            ({"group_id": str(group_id)}, 4),
            ({"template_id": str(template_id)}, 4),
            ({"template_id": str(uuid4())}, 0),
        ]:
            response = client.get(base, params=filters)
            assert response.status_code == 200, response.text
            assert len(response.json()["items"]) == total
        with psycopg.connect(database) as connection:
            connection.execute(
                "UPDATE hangar.agent_instance SET status_id=6,ended_at=now(),"
                "end_reason='thread_lost' WHERE id=%s",
                (ids[0],),
            )
            # Simulate a later deployment while the existing instance keeps its binding.
            connection.execute(
                "INSERT INTO hangar.harness_profile_revision "
                "(harness_id,revision,name,description,connector_id,instructions,"
                "default_model,default_effort) "
                "SELECT harness_id,revision+1,'Later profile',description,connector_id,"
                "'New instructions',"
                "default_model,default_effort FROM hangar.harness_profile_revision WHERE id=%s",
                (harness_revision,),
            )
            connection.execute(
                "UPDATE hangar.harness_profile SET revision=revision+1,name='Later profile' "
                "WHERE id=%s",
                (harness_id,),
            )
        last = client.get(base, params={"limit": 2, "cursor": body["next_cursor"]}).json()
        assert last["snapshot"] == body["snapshot"]
        assert {item["id"] for item in body["items"] + last["items"]} == set(ids)
        bound = client.get(base + "/" + ids[-1]).json()
        assert (
            bound["harness"]["label"] != "Later profile"
            and bound["bound_revisions"] == ended.json()["bound_revisions"]
        )
        assert client.get(base + f"/{uuid4()}").status_code == 404
        assert client.get(base + "?status=made_up").status_code == 422
        assert client.get(base + "?unknown_filter=1").status_code == 422
        assert UUID(bound["conversation_id"])


@pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1",
    reason="Enable installed OpenCode API integration",
)
def test_create_two_native_instances_and_replay_after_restart(database, tmp_path, monkeypatch):
    monkeypatch.setenv("WINGMAN_INSTANCE_CREATE_DSN", database)
    config = tmp_path / "hangar.toml"
    node_id, cluster_id = uuid4(), uuid4()
    config.write_text(
        f'service="hangar"\ndeployment_id="{uuid4()}"\ndeployment_label="Create test"\n'
        f'node_id="{node_id}"\ncluster_id="{cluster_id}"\nnode_role="main"\n'
        'ssh_user="owner"\nssh_host="main"\n[database]\ndsn_env="WINGMAN_INSTANCE_CREATE_DSN"\n'
    )
    settings = load_settings(config, "hangar")
    refs = []
    payloads = []
    try:
        with TestClient(create_app(settings, config)) as client:
            template = next(
                row
                for row in client.get("/api/v1/templates").json()["items"]
                if row["code"] == "backend_developer"
            )
            group = next(
                row
                for row in client.get("/api/v1/groups").json()["items"]
                if row["base_group"] == "drone"
            )
            for index in range(2):
                payload = {
                    "actor": {"kind": "commander"},
                    "node_id": str(node_id),
                    "label": f"Worker {index}",
                    "group_id": group["id"],
                    "template_id": template["id"],
                    "harness_id": template["recommended_profile"]["id"],
                    "workspace": str(tmp_path),
                    "model": "openai/gpt-6.1-terra",
                    "effort": "low",
                }
                headers = {"Idempotency-Key": f"worker-{index}"}
                response = client.post("/api/v1/instances", json=payload, headers=headers)
                assert response.status_code in (201, 202), response.text
                row = response.json()
                for _ in range(100):
                    row = client.get("/api/v1/instances/" + row["id"]).json()
                    if row["status"] == "idle":
                        break
                    time.sleep(0.05)
                assert row["status"] == "idle", row
                refs.append(row)
                payloads.append(payload)
                replay = client.post("/api/v1/instances", json=payload, headers=headers)
                assert replay.status_code == 201 and replay.json()["id"] == row["id"]
                assert row["conversation_id"] and row["bound_revisions"]["template"] == 1
                assert row["model"] == "openai/gpt-6.1-terra" and row["effort"] == "low"
            assert refs[0]["thread_ref"] != refs[1]["thread_ref"]
            assert refs[0]["conversation_id"] != refs[1]["conversation_id"]
            assert client.get("/health/ready").status_code == 200
        with TestClient(create_app(settings, config)) as client:
            for index, row in enumerate(refs):
                read = client.get("/api/v1/instances/" + row["id"]).json()
                assert read == row
                replay = client.post(
                    "/api/v1/instances",
                    json=payloads[index],
                    headers={"Idempotency-Key": f"worker-{index}"},
                )
                assert replay.status_code == 201 and replay.json() == row
            assert len(client.get("/api/v1/instances").json()["items"]) == 2
    finally:
        # Only the two native sessions created by this isolated test are removed.
        import asyncio
        from pathlib import Path

        from hangar.coding_agent_connector.runtime import OpenCodeRuntime

        async def cleanup():
            runtime = OpenCodeRuntime()
            try:
                provider = await runtime.provider(Path(tmp_path))
                for row in refs:
                    await provider.rpc.call("session/delete", {"sessionId": row["thread_ref"]})
            finally:
                await runtime.close()

        if refs:
            asyncio.run(cleanup())


@pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1", reason="Enable native settings API integration"
)
def test_settings_conflict_replay_and_confirmed_loss(creation_job, database, tmp_path):
    from pathlib import Path

    import tomlkit

    config = tmp_path / "hangar.toml"
    config.write_text(
        tomlkit.dumps(creation_job.settings.model_dump(mode="json", exclude_none=True))
    )
    app = create_app(creation_job.settings, config)
    thread_ref = None
    try:
        with TestClient(app) as client:
            route = f"/api/v1/instances/{creation_job.instance_id}"
            for _ in range(150):
                initial = client.get(route)
                if initial.json()["status"] == "idle":
                    break
                time.sleep(0.05)
            assert initial.json()["status"] == "idle", initial.text
            thread_ref = initial.json()["thread_ref"]
            change = {"actor": {"kind": "commander"}, "effort": "medium"}
            headers = {"Idempotency-Key": "medium-setting", "If-Match": initial.headers["etag"]}
            # Settings qualification changes metadata only; no model turn runs at medium effort.
            medium = client.patch(route + "/settings", json=change, headers=headers)
            assert medium.status_code == 200, medium.text
            assert medium.json()["effort"] == "medium" and medium.json()["thread_ref"] == thread_ref
            assert medium.json()["bound_revisions"] == initial.json()["bound_revisions"]
            stale = client.patch(
                route + "/settings",
                json=change,
                headers=headers | {"Idempotency-Key": "stale-change"},
            )
            assert (
                stale.status_code == 412
                and stale.json()["current_revision"] == medium.json()["revision"]
            )
            current = client.get(route)
            invalid = client.patch(
                route + "/settings",
                json={"actor": {"kind": "commander"}, "effort": "invented-effort"},
                headers={"Idempotency-Key": "invalid-effort", "If-Match": current.headers["etag"]},
            )
            assert invalid.status_code == 422 and invalid.json()["fields"][0]["path"] == "effort"
            assert client.get(route).json()["effort"] == "medium"
            low = client.patch(
                route + "/settings",
                json={"actor": {"kind": "commander"}, "effort": "low"},
                headers={"Idempotency-Key": "restore-low", "If-Match": current.headers["etag"]},
            )
            assert low.status_code == 200 and low.json()["effort"] == "low", low.text
            replay = client.patch(route + "/settings", json=change, headers=headers)
            assert replay.status_code == 200 and replay.json() == medium.json()
            assert client.get(route).json()["effort"] == "low"

            async def delete_native_thread():
                provider = await app.state.runtime.provider(Path(tmp_path))
                await provider.rpc.call("session/delete", {"sessionId": thread_ref})

            client.portal.call(delete_native_thread)
            current = client.get(route)
            lost = client.patch(
                route + "/settings",
                json={"actor": {"kind": "commander"}, "effort": "low"},
                headers={"Idempotency-Key": "loss-check", "If-Match": current.headers["etag"]},
            )
            assert lost.status_code == 409 and lost.json()["code"] == "thread_lost", lost.text
            ended = client.get(route).json()
            assert ended["status"] == "ended" and ended["end_reason"] == "thread_lost"
            assert ended["thread_ref"] == thread_ref
        with psycopg.connect(database) as connection:
            assert connection.execute(
                "SELECT count(*) FROM hangar.thread_loss WHERE reported_at IS NULL"
            ).fetchone() == (1,)
            assert connection.execute(
                "SELECT response_status FROM hangar.operation_receipt WHERE id=%s",
                (creation_job.receipt_id,),
            ).fetchone() == (201,)
    finally:
        if thread_ref:
            import asyncio

            from hangar.coding_agent_connector.runtime import OpenCodeRuntime

            async def cleanup():
                runtime = OpenCodeRuntime()
                try:
                    provider = await runtime.provider(Path(tmp_path))
                    await provider.rpc.call("session/delete", {"sessionId": thread_ref})
                finally:
                    await runtime.close()

            asyncio.run(cleanup())
