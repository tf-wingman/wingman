"""Two real native threads share Commander knowledge through the production HTTPS API."""

import asyncio
import json
import os
import socket
import ssl
import subprocess
import threading
import time
from uuid import UUID, uuid4

import httpx
import pytest
import tomlkit
import uvicorn
from hangar.app import create_app
from hangar.chat_adapter.inbox import Incoming, bind_account
from wingman_wire.errors import ApiError
from wingman_wire.settings import Settings

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1" or os.environ.get("WINGMAN_TEST_LLM") != "1",
    reason="Enable installed OpenCode and real LLM turns",
)


def test_original_dm_memory_is_written_and_recalled_by_another_native_thread(
    creation_job, tmp_path
):
    job = creation_job
    certificate, key = tmp_path / "certificate.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
        ],
        check=True,
        capture_output=True,
    )
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    base = f"https://127.0.0.1:{port}/hangar/api/v1"
    settings = Settings.model_validate(
        job.settings.model_dump()
        | {
            "port": port,
            "path_prefix": "/hangar",
            "https_base": base,
            "tls": {"certificate": certificate, "private_key": key, "ca_file": certificate},
            "commander_handles": {"telegram": "test_commander"},
        }
    )
    config = tmp_path / "hangar.toml"
    config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
    root = create_app(settings, config)
    app = root.state.service_app
    observed = []

    @app.middleware("http")
    async def observe_memory(request, call_next):
        response = await call_next(request)
        if request.url.path.endswith("/api/v1/memory") and not request.headers.get(
            "X-Test-Observer"
        ):
            observed.append((request.method, str(request.url), response.status_code))
        return response

    loop = asyncio.new_event_loop()
    server = uvicorn.Server(
        uvicorn.Config(
            root,
            host="127.0.0.1",
            port=port,
            ssl_certfile=str(certificate),
            ssl_keyfile=str(key),
            log_level="warning",
            access_log=False,
        )
    )

    def serve():
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(server.serve())
        finally:
            loop.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    threads = []

    def call(coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, loop).result(timeout=180)

    async def incoming(instance, text):
        account_id = await bind_account(
            app.state.database, settings, UUID(instance["id"]), "telegram", instance["id"]
        )
        return await app.state.chat.ingress.accept(
            Incoming(
                account_id=account_id,
                message_id=str(uuid4()),
                dm_id="isolated-test-dm",
                sender_handle="test_commander",
                text=text,
                attachments=[],
            )
        )

    async def finished(receipt):
        async with asyncio.timeout(160):
            while True:
                try:
                    turn = await app.state.harness.current(receipt["id"])
                except ApiError as error:
                    if error.body.code != "unknown_turn":
                        raise
                else:
                    if turn["state"] not in ("pending", "running"):
                        return turn
                await asyncio.sleep(0.05)

    async def cleanup():
        async with app.state.database.transaction() as connection:
            bindings = await (
                await connection.execute(
                    "SELECT provider_thread_ref FROM hangar.thread_binding WHERE node_id=%s",
                    (settings.node_id,),
                )
            ).fetchall()
        if bindings:
            provider = await app.state.runtime.provider(tmp_path)
            for binding in bindings:
                await provider.rpc.call(
                    "session/delete", {"sessionId": binding["provider_thread_ref"]}
                )

    try:
        with httpx.Client(
            base_url=base + "/",
            verify=ssl.create_default_context(cafile=certificate),
            timeout=30,
            headers={"X-Test-Observer": "1"},
        ) as client:
            for _ in range(200):
                assert thread.is_alive(), "Hangar HTTPS server exited during startup"
                try:
                    if client.get("meta").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("Hangar HTTPS server did not become ready")
            template = next(
                item
                for item in client.get("templates").json()["items"]
                if item["code"] == "hangar_administrator"
            )
            groups = {item["base_group"]: item for item in client.get("groups").json()["items"]}

            def spawn(group):
                response = client.post(
                    "instances",
                    headers={"Idempotency-Key": group},
                    json={
                        "actor": {"kind": "commander"},
                        "node_id": str(settings.node_id),
                        "label": group,
                        "group_id": groups[group]["id"],
                        "template_id": template["id"],
                        "harness_id": template["recommended_profile"]["id"],
                        "workspace": str(tmp_path),
                        "model": "openai/gpt-6.1-sol",
                        "effort": "low",
                    },
                )
                assert response.status_code == 201, response.text
                instance = response.json()
                threads.append(instance["thread_ref"])
                return instance

            coordinator, wingman = spawn("coordinator"), spawn("wingman")
            marker = "DISPATCH_SEAL_" + uuid4().hex
            wording = (
                f"Remember this confirmed cluster vocabulary: dispatch seal means {marker}. "
                "Store this dictionary meaning in Shared Memory through its API. "
                "Do not write the meaning to workspace files. Reply SAVED after storage succeeds."
            )
            source = call(incoming(coordinator, wording))
            first = call(finished(source))
            assert first["state"] == "completed", first
            memories = client.get("memory", params={"term": "dispatch seal"}).json()["items"]
            assert len(memories) == 1, first["output"]
            memory = memories[0]
            assert marker in memory["text"] and memory["source_message_id"] == str(source["id"])
            assert memory["supporting_text"] in wording and memory["certainty"] == "confirmed"
            assert any(method == "POST" and status == 201 for method, _, status in observed)
            before_recall = len(observed)
            second_source = call(
                incoming(
                    wingman,
                    "Look up dispatch seal in Shared Memory. Return only its recorded value. "
                    "Do not search local files or ask another agent.",
                )
            )
            second = call(finished(second_source))
            assert second["state"] == "completed" and marker in second["output"], second
            assert marker not in second["prompt"]
            assert any(
                method == "GET" and status == 200 for method, _, status in observed[before_recall:]
            )
            assert coordinator["thread_ref"] != wingman["thread_ref"]
            assert len(client.get("memory").json()["items"]) == 1
            (tmp_path / "qualification.json").write_text(
                json.dumps(
                    {
                        "coordinator": coordinator["id"],
                        "wingman": wingman["id"],
                        "source_message_id": str(source["id"]),
                        "memory_id": memory["id"],
                        "supporting_text": memory["supporting_text"],
                        "native_api_calls": observed,
                        "recalled_output": second["output"],
                        "distinct_threads": threads,
                    },
                    indent=2,
                )
            )
    finally:
        try:
            if server.started and thread.is_alive():
                call(cleanup())
        finally:
            server.should_exit = True
            thread.join(timeout=20)
            assert not thread.is_alive(), "Hangar did not shut down its owned test server"
