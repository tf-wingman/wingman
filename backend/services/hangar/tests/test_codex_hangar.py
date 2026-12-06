"""Real Codex is selected through Hangar's catalog, registry, harness and restart path."""

import asyncio
import os
from uuid import UUID, uuid4

import psycopg
import pytest
import tomlkit
from fastapi.testclient import TestClient
from hangar.agent_harness.turn import CommanderText
from hangar.app import create_app
from hangar.coding_agent_connector.codex import Codex

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_CODEX") != "1" or os.environ.get("WINGMAN_TEST_LLM") != "1",
    reason="Enable installed Codex and actual model turns",
)


def test_probe_catalog_spawn_native_turn_and_same_thread_after_hangar_restart(
    creation_job, database, tmp_path
):
    job = creation_job
    # This test exercises Codex exclusively; do not provision the unused default fixture worker.
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=6,ended_at=clock_timestamp(),"
            "end_reason='fixture_not_executed' WHERE id=%s",
            (job.instance_id,),
        )
    config = tmp_path / "hangar.toml"
    config.write_text(tomlkit.dumps(job.settings.model_dump(mode="json", exclude_none=True)))
    thread_ref = None
    try:
        app = create_app(job.settings, config)
        with TestClient(app) as client:
            probe = client.post(
                "/api/v1/coding-tools/codex/probes",
                json={"actor": {"kind": "commander"}},
                headers={"Idempotency-Key": "native-codex-probe"},
            )
            assert probe.status_code == 201, probe.text
            settings = probe.json()["supported_settings"]
            assert any(
                row["model"] == "gpt-6.1-sol" and "low" in row["efforts"] for row in settings
            )
            assert (
                client.post(
                    "/api/v1/coding-tools/codex/probes",
                    json={"actor": {"kind": "commander"}},
                    headers={"Idempotency-Key": "native-codex-probe"},
                ).json()
                == probe.json()
            )
            template = next(
                item
                for item in client.get("/api/v1/templates").json()["items"]
                if item["code"] == "hangar_administrator"
            )
            profile = client.get(
                f"/api/v1/harnesses/{template['recommended_profile']['id']}"
            ).json()
            cloned = client.post(
                f"/api/v1/harnesses/{profile['id']}/clones",
                headers={"Idempotency-Key": "codex-profile"},
                json={
                    "actor": {"kind": "commander"},
                    "source_revision": profile["revision"],
                    "overrides": {
                        "name": "Codex Administrator",
                        "connector": "codex",
                        "default_model": "gpt-6.1-sol",
                        "default_effort": "low",
                    },
                },
            )
            assert cloned.status_code == 201, cloned.text
            group = next(
                item
                for item in client.get("/api/v1/groups").json()["items"]
                if item["base_group"] == "coordinator"
            )
            spawned = client.post(
                "/api/v1/instances",
                headers={"Idempotency-Key": "codex-instance"},
                json={
                    "actor": {"kind": "commander"},
                    "node_id": str(job.settings.node_id),
                    "label": "Hosted Codex",
                    "group_id": group["id"],
                    "template_id": template["id"],
                    "harness_id": cloned.json()["id"],
                    "workspace": str(tmp_path),
                },
            )
            assert spawned.status_code == 201, spawned.text
            instance = spawned.json()
            thread_ref = instance["thread_ref"]
            assert instance["connector"] == "codex" and instance["model"] == "gpt-6.1-sol"
            request = CommanderText(
                request_id=uuid4(),
                instance_id=UUID(instance["id"]),
                text="Reply exactly HOSTED_CODEX_753 without using tools.",
            )

            async def execute():
                return await app.state.harness.commander_text(request, timeout=120)

            first = client.portal.call(execute)
            assert (
                first["state"] == "completed" and first["output"].strip() == "HOSTED_CODEX_753"
            ), first
            with psycopg.connect(database) as connection:
                assert connection.execute(
                    "SELECT connector_id FROM hangar.thread_binding WHERE instance_id=%s",
                    (instance["id"],),
                ).fetchone() == (2,)
                assert (
                    connection.execute(
                        "SELECT count(*) FROM hangar.connector_observation WHERE connector_id=2"
                    ).fetchone()[0]
                    == 2
                )
        app = create_app(job.settings, config)
        with TestClient(app) as client:
            route = f"/api/v1/instances/{instance['id']}"
            current = client.get(route)
            assert current.json()["thread_ref"] == thread_ref
            patched = client.patch(
                route + "/settings",
                headers={"Idempotency-Key": "codex-settings", "If-Match": current.headers["etag"]},
                json={"actor": {"kind": "commander"}, "model": "gpt-6.1-sol", "effort": "low"},
            )
            assert patched.status_code == 200, patched.text

            async def recall():
                assert await app.state.harness.commander_text(request, timeout=120) == first
                return await app.state.harness.commander_text(
                    CommanderText(
                        request_id=uuid4(),
                        instance_id=request.instance_id,
                        text=(
                            "What exact codeword did you return before? "
                            "Reply only that word, without tools."
                        ),
                    ),
                    timeout=120,
                )

            second = client.portal.call(recall)
            assert (
                second["state"] == "completed" and second["output"].strip() == "HOSTED_CODEX_753"
            ), second
            transcript = client.get(
                f"/api/v1/conversations/{instance['conversation_id']}/entries"
            ).json()["items"]
            assert [row["text"] for row in transcript] == [
                first["prompt"],
                first["output"],
                second["prompt"],
                second["output"],
            ]
            latest_profile = client.get(f"/api/v1/harnesses/{cloned.json()['id']}").json()
            assert latest_profile["supported_settings"] == settings
    finally:
        if thread_ref:

            async def cleanup():
                provider = await Codex.start(tmp_path)
                try:
                    await provider.rpc.call("thread/delete", {"threadId": thread_ref})
                finally:
                    await provider.close()

            asyncio.run(cleanup())
