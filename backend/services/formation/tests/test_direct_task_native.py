"""Real TLS services and installed providers execute a Formation Task through Done."""

import asyncio
import getpass
import json
import os
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
import tomlkit
from hangar.coding_agent_connector.runtime import CONNECTOR_IDS, ConnectorRuntime
from wingman_wire.settings import Settings

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1" or os.environ.get("WINGMAN_TEST_LLM") != "1",
    reason="Enable installed OpenCode and real model turns",
)


def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@pytest.mark.parametrize(
    "scenario,connector",
    [
        ("normal", "opencode"),
        ("disconnect", "opencode"),
        ("stop", "opencode"),
        ("steer", "opencode"),
        pytest.param(
            "normal",
            "codex",
            marks=pytest.mark.skipif(
                os.environ.get("WINGMAN_TEST_CODEX") != "1",
                reason="Enable installed Codex qualification",
            ),
        ),
        pytest.param(
            "normal",
            "claude_code",
            marks=pytest.mark.skipif(
                os.environ.get("WINGMAN_TEST_CLAUDE") != "1",
                reason="Enable installed Claude Code qualification",
            ),
        ),
    ],
)
def test_real_direct_task_and_acceptance_disconnect(database, tmp_path, scenario, connector):
    disconnect, stop = scenario == "disconnect", scenario == "stop"
    steer = scenario == "steer"
    expected_marker = "STEERED_TASK_READY_992" if steer else "DIRECT_TASK_READY_542"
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
    context = ssl.create_default_context(cafile=certificate)
    node_id, cluster_id = uuid4(), uuid4()
    formation_port, hangar_port = port(), port()
    formation_url = f"https://127.0.0.1:{formation_port}/formation/api/v1"
    hangar_url = f"https://127.0.0.1:{hangar_port}/hangar/api/v1"
    workspace = tmp_path / "project"
    workspace.mkdir()
    common = {
        "database": {"dsn_env": "WINGMAN_DIRECT_TASK_DSN"},
        "tls": {"certificate": certificate, "private_key": key, "ca_file": certificate},
    }
    formation = Settings(
        service="formation",
        deployment_id=uuid4(),
        deployment_label="Direct Task Formation",
        port=formation_port,
        path_prefix="/formation",
        **common,
    )
    hangar = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Direct Task Hangar",
        port=hangar_port,
        path_prefix="/hangar",
        node_id=node_id,
        cluster_id=cluster_id,
        node_role="main",
        ssh_user=getpass.getuser(),
        ssh_host="127.0.0.1",
        https_base=hangar_url,
        formation_url=formation_url,
        heartbeat_interval=2,
        **common,
    )
    processes, logs, threads = [], [], []
    clients = []
    marker = tmp_path / "accepted-disconnect"

    def launch(settings):
        config = tmp_path / (settings.service + ".toml")
        config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
        log = (tmp_path / (settings.service + ".log")).open("w+")
        logs.append(log)
        executable = shutil.which("wingman-" + settings.service + "-server")
        assert executable
        command = [executable, "--config", str(config)]
        if settings.service == "hangar" and disconnect:
            command = [
                sys.executable,
                str(Path(__file__).parent / "support/native_hangar.py"),
                "--disconnect-marker",
                str(marker),
                "--config",
                str(config),
            ]
        environment = os.environ.copy()
        environment.pop("WINGMAN_TEST_DATABASE_URL", None)
        environment["WINGMAN_DIRECT_TASK_DSN"] = database
        process = subprocess.Popen(
            command, stdout=log, stderr=log, env=environment, start_new_session=True
        )
        processes.append(process)
        base = formation_url if settings.service == "formation" else hangar_url
        client = httpx.Client(base_url=base + "/", verify=context, timeout=20)
        clients.append(client)
        for _ in range(200):
            if process.poll() is not None:
                log.seek(0)
                raise AssertionError(log.read())
            try:
                if client.get("meta").status_code == 200:
                    return client
            except httpx.TransportError:
                pass
            time.sleep(0.05)
        raise AssertionError("Service did not become ready")

    try:
        formation_client = launch(formation)
        hangar_client = launch(hangar)
        templates = {item["code"]: item for item in hangar_client.get("templates").json()["items"]}
        groups = {item["base_group"]: item for item in hangar_client.get("groups").json()["items"]}
        project_id = uuid4()

        def spawn(group, code):
            template = templates[code]
            harness_id = template["recommended_profile"]["id"]
            tool = connector if group in ("drone", "direct") else "opencode"
            model = "openai/gpt-6.1-terra" if group == "drone" else "openai/gpt-6.1-sol"
            if tool == "codex":
                model = "gpt-6.1-terra"
                probe = hangar_client.post(
                    f"coding-tools/{tool}/probes",
                    json={"actor": {"kind": "commander"}},
                    headers={"Idempotency-Key": f"{tool}-probe"},
                )
                assert probe.status_code == 201, probe.text
                assert any(
                    setting["model"] == model and "low" in setting["efforts"]
                    for setting in probe.json()["supported_settings"]
                ), probe.text
            elif tool == "claude_code":
                model = "claude-haiku-5-5"
            if tool != "opencode":
                profile = hangar_client.get(f"harnesses/{harness_id}").json()
                cloned = hangar_client.post(
                    f"harnesses/{harness_id}/clones",
                    headers={"Idempotency-Key": f"{tool}-{group}-profile"},
                    json={
                        "actor": {"kind": "commander"},
                        "source_revision": profile["revision"],
                        "overrides": {
                            "name": f"{tool} {group} qualification",
                            "connector": tool,
                            "default_model": model,
                            "default_effort": "low",
                        },
                    },
                )
                assert cloned.status_code == 201, cloned.text
                harness_id = cloned.json()["id"]
            request = {
                "actor": {"kind": "commander"},
                "node_id": str(node_id),
                "label": group,
                "group_id": groups[group]["id"],
                "template_id": template["id"],
                "harness_id": harness_id,
                "workspace": str(workspace),
                "model": model,
                "effort": "low",
            }
            if group == "project_manager":
                request["project_id"] = str(project_id)
            response = hangar_client.post(
                "instances", json=request, headers={"Idempotency-Key": group}
            )
            assert response.status_code == 201, response.text
            instance = response.json()
            threads.append((tool, instance["thread_ref"]))
            return instance

        administrator = spawn("coordinator", "hangar_administrator")
        manager = spawn("project_manager", "project_manager")
        drone = spawn("drone", "backend_developer")
        project = formation_client.post(
            "projects",
            headers={"Idempotency-Key": "project"},
            json={
                "actor": {"kind": "agent", "id": administrator["id"]},
                "project_id": str(project_id),
                "name": "Direct Task proof",
                "workspace": str(workspace),
                "project_manager_id": manager["id"],
                "resources": [],
            },
        )
        assert project.status_code == 201, project.text
        description = (
            "Create receipt.txt in your current workspace with exactly "
            "DIRECT_TASK_READY_542 and a newline, using a file editing tool. "
            "Do not read or change any other file. Verify its contents. "
            "Return a successful task outcome with comment DIRECT_TASK_READY_542."
        )
        if stop or steer:
            description = (
                "First use a shell tool to run python -c 'import time; time.sleep(10)'. "
                "Wait for that tool to finish before doing the file work. " + description
            )
        response = formation_client.post(
            "tasks",
            headers={"Idempotency-Key": "direct-task"},
            json={
                "actor": {"kind": "agent", "id": manager["id"]},
                "creator_id": manager["id"],
                "project_id": str(project_id),
                "assignee_id": drone["id"],
                "tester_id": None,
                "fixer_id": None,
                "related_task_ids": [],
                "payload": {
                    "title": "Write integration proof",
                    "description": description,
                    "attachments": [],
                },
            },
        )
        assert response.status_code == 201, response.text
        task = response.json()
        route = "tasks/" + task["task_id"]
        if stop:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                detail = formation_client.get(route).json()
                if detail["status"] == "in_progress":
                    break
                time.sleep(0.05)
            assert detail["status"] == "in_progress", detail
            request = formation_client.post(
                route + "/stops",
                headers={"Idempotency-Key": "hard-stop"},
                json={"actor": {"kind": "commander"}, "reason": "Verify native cancellation"},
            )
            assert request.status_code == 201, request.text
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                detail = formation_client.get(route).json()
                if detail["stop"]["state"] == "confirmed":
                    break
                time.sleep(0.05)
            assert (
                detail["status"] == "stopped_by_user" and detail["stop"]["state"] == "confirmed"
            ), detail
            continued = formation_client.post(
                route + "/resumptions",
                headers={"Idempotency-Key": "resume"},
                json={
                    "actor": {"kind": "commander"},
                    "reason": "Continue the same work",
                    "interruption_entry_id": request.json()["entry_id"],
                },
            )
            assert continued.status_code == 201, continued.text
        if steer:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                detail = formation_client.get(route).json()
                if detail["status"] == "in_progress":
                    break
                time.sleep(0.05)
            assert detail["status"] == "in_progress", detail
            amended = formation_client.post(
                route + "/entries",
                headers={"Idempotency-Key": "scope-amendment"},
                json={
                    "actor": {"kind": "agent", "id": manager["id"]},
                    "kind": "scope_amendment",
                    "payload": {
                        "comment": "Replace the receipt marker and final task-comment "
                        f"requirement with {expected_marker}. Continue the same work.",
                        "attachments": [],
                    },
                    "amendment": {
                        "description": f"Create receipt.txt containing exactly {expected_marker} "
                        "and a newline using a file editing tool. Verify its contents. "
                        f"Return a successful task outcome with comment {expected_marker}. "
                        "Do not read or change any other file."
                    },
                },
            )
            assert amended.status_code == 201, amended.text
        deadline = time.monotonic() + 120
        decided = set()
        while time.monotonic() < deadline:
            detail = formation_client.get(route).json()
            if detail["status"] in ("done", "failed", "blocked", "cancelled"):
                break
            if connector == "claude_code":
                instance_route = f"instances/{drone['id']}"
                state = hangar_client.get(f"{instance_route}/coding").json()
                for decision in state["requests"]:
                    if decision["closed"] or decision["id"] in decided:
                        continue
                    assert decision["prompt"]["detail"].strip() == str(workspace / "receipt.txt")
                    assert any(item["id"] == "allow-once" for item in decision["prompt"]["choices"])
                    answered = hangar_client.post(
                        f"{instance_route}/turns/{decision['request_id']}/requests/"
                        f"{decision['id']}/answer",
                        headers={"Idempotency-Key": str(uuid4())},
                        json={"choice": "allow-once"},
                    )
                    assert answered.status_code == 200, answered.text
                    decided.add(decision["id"])
            time.sleep(0.1)
        assert detail["status"] == "done", detail
        assert (workspace / "receipt.txt").read_bytes() == (expected_marker + "\n").encode()
        history = formation_client.get(route + "/history").json()["items"]
        kinds = (
            ["created", "started", "stopped", "resumed", "started", "done"]
            if stop
            else [
                "created",
                "started",
                "done",
            ]
        )
        if steer:
            kinds = ["created", "started", "scope_amendment", "done"]
        assert [entry["kind"] for entry in history] == kinds
        assert [entry["sequence"] for entry in history] == list(range(1, len(kinds) + 1))
        assert history[-1]["payload"]["comment"] == expected_marker
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with psycopg.connect(database) as connection:
                accepted = connection.execute(
                    "SELECT state_id FROM hangar.task_outcome WHERE state_id=2"
                ).fetchone()
            if accepted == (2,):
                break
            time.sleep(0.05)
        assert accepted == (2,)
        transcript = hangar_client.get(
            "conversations/" + drone["conversation_id"] + "/entries"
        ).json()["items"]
        turns = [entry for entry in transcript if entry["kind"] not in ("question", "answer")]
        assert (
            len(turns) == (4 if stop else 3 if steer else 2)
            and turns[0]["kind"] == "input"
            and turns[1]["kind"] == ("input" if steer else "result")
        )
        if connector == "claude_code":
            assert decided
            assert [entry["kind"] for entry in transcript if entry not in turns] == [
                kind for _ in decided for kind in ("question", "answer")
            ]
        assert json.loads(transcript[-1]["text"])["kind"] == "done"
        assert transcript[-1]["task_ref"]["entry_id"] == history[-1]["id"]
        with psycopg.connect(database) as connection:
            expected_turns = 2 if stop else 1
            assert connection.execute("SELECT count(*) FROM hangar.thread_turn").fetchone() == (
                expected_turns,
            )
            assert connection.execute("SELECT count(*) FROM hangar.task_delivery").fetchone() == (
                expected_turns + int(steer),
            )
            assert connection.execute(
                "SELECT count(*) FROM hangar.conversation_entry_in_task_entry"
            ).fetchone() == (1,)
        assert len(set(threads)) == 3
        if disconnect:
            assert marker.read_text() == task["dispatch_id"]
        if connector == "opencode":
            exported = subprocess.run(
                [shutil.which("opencode"), "session", "export", drone["thread_ref"]],
                cwd=workspace,
                check=True,
                capture_output=True,
                text=True,
            )
            native = json.loads(exported.stdout)
            message_types = [message["type"] for message in native["messages"]]
            assert message_types.count("user") == (2 if stop or steer else 1), message_types
        elif connector == "codex":

            async def inspect_native():
                runtime = ConnectorRuntime()
                try:
                    provider = await runtime.provider(workspace, connector_id=2)
                    saved = await provider.rpc.call(
                        "thread/turns/list", {"threadId": drone["thread_ref"], "itemsView": "full"}
                    )
                    return [
                        item
                        for turn in saved["data"]
                        for item in turn["items"]
                        if item["type"] == "userMessage"
                    ]
                finally:
                    await runtime.close()

            user_messages = asyncio.run(inspect_native())
            assert len(user_messages) == 1
            assert user_messages[0]["clientId"] == task["dispatch_id"]
        board = formation_client.get("board").json()
        closed = next(lane for lane in board["lanes"] if lane["code"] == "closed")
        assert closed["total"] == 1 and closed["items"][0]["id"] == task["task_id"]
        report = formation_client.get("reports", params={"snapshot": board["snapshot"]}).json()
        assert report["cohort_size"] == 1 and sum(row["done_count"] for row in report["daily"]) == 1
        assert report["median_elapsed"]["value"] > 0
        direct_receipt = None
        if scenario == "normal":
            direct = spawn("direct", "backend_developer")
            instance_path = f"instances/{direct['id']}"
            path = f"{instance_path}/turns"
            turn_id = str(uuid4())
            headers = {"Idempotency-Key": turn_id}
            marker = "CLAUDE_CODING_OK" if connector == "claude_code" else "DIRECT_CODING_OK"
            message = {"text": f"Reply exactly {marker} without calling any tools."}
            sent = hangar_client.post(path, json=message, headers=headers)
            assert sent.status_code == 202, sent.text
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                receipt = hangar_client.get(f"{path}/{turn_id}").json()
                if receipt["state"] not in ("pending", "running"):
                    break
                time.sleep(0.1)
            assert receipt["state"] == "completed", receipt
            assert hangar_client.post(path, json=message, headers=headers).json() == receipt
            conversation = hangar_client.get(
                f"conversations/{direct['conversation_id']}/entries"
            ).json()["items"]
            assert [entry["id"] for entry in conversation] == [
                receipt["input_entry_id"],
                receipt["output_entry_id"],
            ]
            assert conversation[0]["commander_text"] == message["text"]
            assert conversation[-1]["text"].strip() == marker
            with hangar_client.stream("GET", f"{instance_path}/events") as response:
                assert response.status_code == 200
                lines = response.iter_lines()
                assert next(lines) == "event: snapshot"
                assert next(lines).startswith("id: ")
                snapshot = json.loads(next(lines).removeprefix("data: "))
                assert snapshot["turn"] == receipt
            direct_receipt = receipt
        (tmp_path / "qualification.json").write_text(
            json.dumps(
                {
                    "connector": connector,
                    "task_id": task["task_id"],
                    "status": detail["status"],
                    "dispatch_id": task["dispatch_id"],
                    "native_thread": drone["thread_ref"],
                    "direct_coding_receipt": direct_receipt,
                    "history": [entry["kind"] for entry in history],
                    "board_snapshot": board["snapshot"],
                    "done_cohort": report["cohort_size"],
                },
                indent=2,
            )
        )
    finally:
        for client in clients:
            client.close()
        for process in processes:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
        for log in logs:
            log.close()

        async def cleanup():
            runtime = ConnectorRuntime()
            try:
                for tool, thread in threads:
                    provider = await runtime.provider(workspace, connector_id=CONNECTOR_IDS[tool])
                    if tool == "codex":
                        await provider.rpc.call("thread/delete", {"threadId": thread})
                    else:
                        await provider.rpc.call("session/delete", {"sessionId": thread})
            finally:
                await runtime.close()

        asyncio.run(cleanup())
