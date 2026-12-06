"""Real harness input/output survives complete service and native-process restarts."""

import asyncio
import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
import tomlkit
from fastapi.testclient import TestClient
from hangar.agent_harness.turn import CommanderText
from hangar.app import create_app
from hangar.coding_agent_connector.runtime import OpenCodeRuntime

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1" or os.environ.get("WINGMAN_TEST_LLM") != "1",
    reason="Enable installed OpenCode and real LLM turns",
)


def test_native_conversation_records_exact_io_and_recalls_after_service_restart(
    creation_job, database, tmp_path
):
    job = creation_job
    config = tmp_path / "hangar.toml"
    config.write_text(tomlkit.dumps(job.settings.model_dump(mode="json", exclude_none=True)))
    refs = []
    try:
        app = create_app(job.settings, config)
        with TestClient(app) as client:
            templates = client.get("/api/v1/templates").json()["items"]
            template = next(item for item in templates if item["code"] == "hangar_administrator")
            groups = client.get("/api/v1/groups").json()["items"]
            group = next(item for item in groups if item["base_group"] == "coordinator")
            response = client.post(
                "/api/v1/instances",
                headers={"Idempotency-Key": "native-admin"},
                json={
                    "actor": {"kind": "commander"},
                    "node_id": str(job.settings.node_id),
                    "label": "Native Administrator",
                    "template_id": template["id"],
                    "harness_id": template["recommended_profile"]["id"],
                    "group_id": group["id"],
                    "workspace": str(tmp_path),
                    "model": "openai/gpt-6.1-sol",
                    "effort": "low",
                },
            )
            assert response.status_code == 201, response.text
            instance = response.json()
            refs.append(instance["thread_ref"])
            request = CommanderText(
                request_id=uuid4(),
                instance_id=UUID(instance["id"]),
                text=("Reply exactly HANGAR_STORED_913 without using tools."),
            )

            async def first_turn():
                return await app.state.harness.commander_text(request, timeout=120)

            first = client.portal.call(first_turn)
            assert (
                first["state"] == "completed" and first["output"].strip() == "HANGAR_STORED_913"
            ), first
            assert first["usage"] is not None
            route = "/api/v1/conversations/" + instance["conversation_id"] + "/entries"
            transcript = client.get(route).json()["items"]
            assert [entry["text"] for entry in transcript] == [first["prompt"], first["output"]]
        # New app, new pool, new coding-tool process. The native thread stays the same.
        restarted = create_app(job.settings, config)
        with TestClient(restarted) as client:

            async def replay_and_recall():
                replay = await restarted.state.harness.commander_text(request, timeout=120)
                assert replay == first
                return await restarted.state.harness.commander_text(
                    CommanderText(
                        request_id=uuid4(),
                        instance_id=request.instance_id,
                        text=(
                            "What exact codeword did you return in your previous turn? "
                            "Reply only that codeword without using tools."
                        ),
                    ),
                    timeout=120,
                )

            second = client.portal.call(replay_and_recall)
            assert (
                second["state"] == "completed" and second["output"].strip() == "HANGAR_STORED_913"
            ), second
            assert client.get("/api/v1/instances/" + instance["id"]).json()["thread_ref"] == refs[0]
            transcript = client.get(route).json()["items"]
            assert [entry["sequence"] for entry in transcript] == [1, 2, 3, 4]
            assert [entry["text"] for entry in transcript] == [
                first["prompt"],
                first["output"],
                second["prompt"],
                second["output"],
            ]
    finally:

        async def cleanup():
            runtime = OpenCodeRuntime()
            try:
                # The creation fixture also reserves its own Drone, provisioned by startup.
                with psycopg.connect(database) as connection:
                    rows = connection.execute(
                        "SELECT provider_thread_ref FROM hangar.thread_binding WHERE node_id=%s",
                        (job.settings.node_id,),
                    ).fetchall()
                if rows:
                    provider = await runtime.provider(Path(tmp_path))
                    for row in rows:
                        await provider.rpc.call("session/delete", {"sessionId": row[0]})
            finally:
                await runtime.close()

        asyncio.run(cleanup())
