"""Real SSH approval and TLS membership across two isolated hostname namespaces."""

import asyncio
import getpass
import os
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_NAMESPACES") != "1",
    reason="Enable Linux hostname-namespace integration explicitly",
)


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def membership_rows(rows):
    return [
        {key: value for key, value in row.items() if key not in {"reachability", "observed_at"}}
        for row in rows
    ]


def test_real_main_secondary_admission_and_restart(database, tmp_path):
    certificate, key = tmp_path / "certificate.pem", tmp_path / "tls-key.pem"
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
    identity = tmp_path / "client-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(identity)], check=True)
    cluster_id = uuid4()
    helper = Path(__file__).parent / "support/namespace_host.py"
    processes = []
    logs = []
    nodes = []
    native_threads = []

    def launch(node):
        log = (tmp_path / f"{node['role']}-{len(logs)}.log").open("w+")
        logs.append(log)
        process = subprocess.Popen(
            [
                "unshare",
                "--user",
                "--map-current-user",
                "--uts",
                "--keep-caps",
                "--fork",
                sys.executable,
                str(helper),
                node["hostname"],
                shutil.which("sshd"),
                str(node["ssh_config"]),
                shutil.which("wingman-hangar-server"),
                str(node["config"]),
            ],
            start_new_session=True,
            stdout=log,
            stderr=log,
            env=os.environ | {"WINGMAN_MEMBERSHIP_PROCESS_DSN": database},
        )
        processes.append(process)
        for _ in range(150):
            if process.poll() is not None:
                log.seek(0)
                pytest.fail(log.read())
            try:
                response = node["client"].get("meta")
                if response.status_code == 200:
                    return process
            except httpx.TransportError:
                pass
            time.sleep(0.05)
        log.seek(0)
        pytest.fail("Host did not become ready: " + log.read())

    try:
        for role in ("main", "secondary"):
            node_id = uuid4()
            hostname = f"wingman-{role}-{node_id.hex[:8]}"
            https_port, ssh_port = available_port(), available_port()
            host_key = tmp_path / f"{role}-host-key"
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(host_key)], check=True
            )
            ssh_config = tmp_path / f"{role}-sshd.conf"
            ssh_config.write_text(
                f"Port {ssh_port}\nListenAddress 127.0.0.1\nHostKey {host_key}\n"
                f"PidFile {tmp_path}/{role}.pid\nAuthorizedKeysFile {identity}.pub\n"
                "StrictModes no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"
                f"UsePAM no\nAllowUsers {getpass.getuser()}\n"
            )
            base = f"https://127.0.0.1:{https_port}/remote/api/v1"
            config = tmp_path / f"{role}.toml"
            config.write_text(
                f'service="hangar"\ndeployment_id="{uuid4()}"\ndeployment_label="{role}"\n'
                f'node_id="{node_id}"\ncluster_id="{cluster_id}"\nnode_role="{role}"\n'
                f'ssh_user="{getpass.getuser()}"\nssh_host="127.0.0.1"\nssh_port={ssh_port}\n'
                f'https_base="{base}"\nport={https_port}\npath_prefix="/remote"\nheartbeat_interval=1\n'
                f'[ssh_identities]\nfleet="{identity}"\n'
                '[database]\ndsn_env="WINGMAN_MEMBERSHIP_PROCESS_DSN"\n'
                f'[tls]\ncertificate="{certificate}"\nprivate_key="{key}"\nca_file="{certificate}"\n'
            )
            client = httpx.Client(
                base_url=base + "/",
                verify=ssl.create_default_context(cafile=certificate),
                timeout=20,
            )
            node = {
                "id": str(node_id),
                "role": role,
                "hostname": hostname,
                "ssh_port": ssh_port,
                "https_base": base,
                "config": config,
                "ssh_config": ssh_config,
                "client": client,
            }
            nodes.append(node)
            launch(node)
        main, secondary = nodes
        commander = main["client"]
        for node in nodes:
            installed = node["client"].get("node-identity").json()
            assert installed["host"] == node["hostname"] and installed["user"] == getpass.getuser()
        assert len(secondary["client"].get("nodes").json()["items"]) == 1
        payload = {
            "actor": {"kind": "commander"},
            "user": getpass.getuser(),
            "host": "127.0.0.1",
            "port": secondary["ssh_port"],
            "identity_ref": "fleet",
            "https_base": secondary["https_base"],
        }
        first = commander.post("node-probes", json=payload, headers={"Idempotency-Key": "discover"})
        assert first.status_code == 200, first.text
        assert first.json()["state"] == "confirmation_required"
        payload["approved_fingerprint"] = first.json()["fingerprint"]
        verified = commander.post(
            "node-probes", json=payload, headers={"Idempotency-Key": "approve"}
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["state"] == "verified"
        assert verified.json()["node_identity"]["host"] == secondary["hostname"]
        membership = commander.get("nodes").json()["membership_etag"]
        added = commander.post(
            "nodes",
            json={"actor": {"kind": "commander"}, "probe_id": verified.json()["probe_id"]},
            headers={"Idempotency-Key": "join", "If-Match": membership},
        )
        assert added.status_code == 201, added.text
        expected = commander.get("nodes").json()["items"]
        assert len(expected) == 2
        assert membership_rows(secondary["client"].get("nodes").json()["items"]) == membership_rows(
            expected
        )
        config_read = commander.get("config", params={"node_id": secondary["id"]})
        assert config_read.status_code == 200, config_read.text
        assert config_read.json()["target"]["id"] == secondary["id"]
        config_body = {
            "actor": {"kind": "commander"},
            "target": config_read.json()["target"],
            "changes": {"commander_handles": {"telegram": "config-test-owner"}},
        }
        config_headers = {
            "Idempotency-Key": "remote-config",
            "If-Match": config_read.headers["etag"],
        }
        config_changed = commander.patch("config", json=config_body, headers=config_headers)
        assert config_changed.status_code == 200, config_changed.text
        assert tomllib.loads(secondary["config"].read_text())["commander_handles"] == {
            "telegram": "config-test-owner"
        }
        assert tomllib.loads(main["config"].read_text())["commander_handles"] == {}
        stale_config = commander.patch(
            "config", json=config_body, headers=config_headers | {"Idempotency-Key": "stale-config"}
        )
        assert stale_config.status_code == 412 and stale_config.json()["current_revision"] == 2
        if os.environ.get("WINGMAN_TEST_OPENCODE") == "1":
            template = next(
                row
                for row in commander.get("templates").json()["items"]
                if row["code"] == "backend_developer"
            )
            group = next(
                row
                for row in commander.get("groups").json()["items"]
                if row["base_group"] == "drone"
            )
            for node in nodes:
                workspace = tmp_path / (node["role"] + "-workspace")
                workspace.mkdir()
                payload = {
                    "actor": {"kind": "commander"},
                    "node_id": node["id"],
                    "label": node["role"] + " worker",
                    "group_id": group["id"],
                    "template_id": template["id"],
                    "harness_id": template["recommended_profile"]["id"],
                    "workspace": str(workspace),
                    "model": "openai/gpt-6.1-terra",
                    "effort": "low",
                }
                created = commander.post(
                    "instances", json=payload, headers={"Idempotency-Key": node["role"] + "-worker"}
                )
                assert created.status_code in (201, 202), created.text
                instance = created.json()
                for _ in range(100):
                    instance = commander.get("instances/" + instance["id"]).json()
                    if instance["status"] == "idle":
                        break
                    time.sleep(0.05)
                assert instance["status"] == "idle" and instance["node"]["id"] == node["id"], (
                    instance
                )
                native_threads.append(instance["thread_ref"])
                node["instance"] = instance
                assert secondary["client"].get("instances/" + instance["id"]).json() == instance
            assert len(set(native_threads)) == 2
            expected = commander.get("nodes").json()["items"]
        os.killpg(processes[-1].pid, signal.SIGTERM)
        processes[-1].wait(timeout=10)
        launch(secondary)
        assert membership_rows(secondary["client"].get("nodes").json()["items"]) == membership_rows(
            expected
        )
        for _ in range(100):
            observed = commander.get("nodes/" + secondary["id"]).json()
            if observed["reachability"] == "reachable":
                break
            time.sleep(0.05)
        assert observed["reachability"] == "reachable" and observed["observed_at"]
        restarted_config = commander.get("config", params={"node_id": secondary["id"]})
        assert restarted_config.status_code == 200 and restarted_config.json()["revision"] == 2
        drift = commander.get("config", params={"node_id": main["id"]}).json()["drift"]
        assert drift["different"] is True and len(drift["observed_nodes"]) == 2
        assert (
            commander.patch("config", json=config_body, headers=config_headers).json()
            == config_changed.json()
        )
        if native_threads:
            instance = secondary["instance"]
            route = "instances/" + instance["id"]
            current = commander.get(route)
            headers = {
                "Idempotency-Key": "remote-settings-after-restart",
                "If-Match": current.headers["etag"],
            }
            payload = {"actor": {"kind": "commander"}, "effort": "low"}
            patched = commander.patch(route + "/settings", json=payload, headers=headers)
            assert patched.status_code == 200, patched.text
            assert patched.json()["thread_ref"] == instance["thread_ref"]
            assert patched.json()["bound_revisions"] == instance["bound_revisions"]
            assert patched.json()["revision"] == instance["revision"] + 1
            # The owning runtime is now offline; Main can still replay its committed result.
            os.killpg(processes[-1].pid, signal.SIGTERM)
            processes[-1].wait(timeout=10)
            replay = commander.patch(route + "/settings", json=payload, headers=headers)
            assert replay.status_code == 200 and replay.json() == patched.json()
    finally:
        for process in processes:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        for node in nodes:
            node["client"].close()
        for log in logs:
            log.close()
        if native_threads:
            from hangar.coding_agent_connector.runtime import OpenCodeRuntime

            async def remove_test_threads():
                runtime = OpenCodeRuntime()
                try:
                    provider = await runtime.provider(tmp_path)
                    for thread_ref in native_threads:
                        await provider.rpc.call("session/delete", {"sessionId": thread_ref})
                finally:
                    await runtime.close()

            asyncio.run(remove_test_threads())
