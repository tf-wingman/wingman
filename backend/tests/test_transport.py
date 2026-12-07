"""Plaintext service traffic requires the startup flag, including WebSocket delivery."""

import os
import shutil
import socket
import subprocess
import time
from contextlib import ExitStack
from uuid import uuid4

import httpx
import psycopg
import pytest
from formation.task.create import check_files
from hangar.task_delivery.files import AttachmentCache
from wingman_wire.client import ServiceClient
from wingman_wire.models import Attachment
from wingman_wire.settings import load_settings
from wingman_wire.transport import validate_api_url, websocket_url


def config(path, service, port=57410, extra=""):
    path.write_text(
        f'service="{service}"\ndeployment_id="{uuid4()}"\n'
        f'deployment_label="HTTP test"\nport={port}\n{extra}'
        '[database]\ndsn_env="WINGMAN_HTTP_PROCESS_DSN"\n'
    )


@pytest.mark.parametrize("service", ["hangar", "formation", "file_store"])
def test_runner_requires_flag_for_plaintext_listener(tmp_path, service):
    path = tmp_path / "service.toml"
    extra = (
        f'node_id="{uuid4()}"\ncluster_id="{uuid4()}"\nnode_role="main"\n'
        'ssh_user="test"\nssh_host="localhost"\n'
        if service == "hangar"
        else ""
    )
    config(path, service, extra=extra)
    executable = shutil.which(f"wingman-{service.replace('_', '-')}-server")
    result = subprocess.run([executable, "--config", str(path)], capture_output=True, text=True)
    assert result.returncode == 2
    assert "explicitly pass --allow-insecure-http" in result.stderr


def test_http_permission_is_cli_only_and_not_serialized(tmp_path):
    path = tmp_path / "service.toml"
    config(path, "formation", extra='file_store_url="http://localhost:57412/api/v1"\n')
    with pytest.raises(ValueError, match="file_store_url"):
        load_settings(path, "formation")
    settings = load_settings(path, "formation", allow_insecure_http=True)
    assert settings.allow_insecure_http
    assert "allow_insecure_http" not in settings.model_dump_json()
    assert "allow_insecure_http" not in settings.model_json_schema()["properties"]
    path.write_text("allow_insecure_http=true\n" + path.read_text())
    with pytest.raises(ValueError, match="Extra inputs"):
        load_settings(path, "formation", allow_insecure_http=True)


@pytest.mark.parametrize("allow", [False, True])
@pytest.mark.parametrize(
    "endpoint",
    [
        "ftp://host/api/v1",
        "http://user:secret@host/api/v1",
        "http://host/api/v1?token=secret",
        "https://host/api/v1#fragment",
    ],
)
def test_opt_in_does_not_allow_other_protocols_or_secret_urls(endpoint, allow):
    with pytest.raises(ValueError):
        validate_api_url(endpoint, allow_insecure_http=allow)


def test_client_and_websocket_transport_policy():
    with pytest.raises(ValueError, match="HTTPS"):
        ServiceClient("http://host/api/v1", "formation")
    assert websocket_url("http://host/prefix/api/v1/connection") == (
        "ws://host/prefix/api/v1/connection"
    )
    assert websocket_url("https://host/prefix/api/v1/connection") == (
        "wss://host/prefix/api/v1/connection"
    )


async def test_plaintext_cluster_connects_and_transfers_immutable_files(database, tmp_path):
    """Launch the three real entry points; HTTP opt-in must reach their internal clients."""
    import hashlib

    ports = {}
    with ExitStack() as sockets:
        for service in ("file_store", "formation", "hangar"):
            available = sockets.enter_context(socket.socket())
            available.bind(("127.0.0.1", 0))
            ports[service] = available.getsockname()[1]
    urls = {name: f"http://127.0.0.1:{port}/api/v1" for name, port in ports.items()}
    node_id, cluster_id = uuid4(), uuid4()
    paths = {}
    for service, port in ports.items():
        extra = ""
        if service != "file_store":
            extra += f'file_store_url="{urls["file_store"]}"\n'
        if service == "hangar":
            extra += (
                f'node_id="{node_id}"\ncluster_id="{cluster_id}"\nnode_role="main"\n'
                'ssh_user="test"\nssh_host="localhost"\nheartbeat_interval=1\n'
                f'https_base="{urls["hangar"]}"\nformation_url="{urls["formation"]}"\n'
            )
        path = paths[service] = tmp_path / f"{service}.toml"
        config(path, service, port, extra)
        if service == "file_store":
            with path.open("a") as stream:
                stream.write(f'[storage]\ndirectory="{tmp_path / "objects"}"\n')

    with ExitStack() as stack:
        processes = []
        logs = []
        for service in ports:
            log = stack.enter_context((tmp_path / f"{service}.log").open("w+"))
            logs.append(log)
            process = subprocess.Popen(
                [
                    shutil.which(f"wingman-{service.replace('_', '-')}-server"),
                    "--config",
                    str(paths[service]),
                    "--allow-insecure-http",
                ],
                stdout=log,
                stderr=log,
                env=os.environ | {"WINGMAN_HTTP_PROCESS_DSN": database},
            )
            processes.append(process)
        try:
            with httpx.Client(timeout=2, trust_env=False) as client:
                for service, port in ports.items():
                    for _ in range(150):
                        assert all(p.poll() is None for p in processes), "A service exited"
                        try:
                            if (
                                client.get(f"http://127.0.0.1:{port}/health/ready").status_code
                                == 200
                            ):
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(0.05)
                    else:
                        pytest.fail(f"{service} HTTP listener did not become ready")
                for _ in range(100):
                    with psycopg.connect(database) as connection:
                        registered = connection.execute(
                            "SELECT 1 FROM formation.runtime_node WHERE node_id=%s "
                            "AND registration_id IS NOT NULL AND disconnected_at IS NULL",
                            (node_id,),
                        ).fetchone()
                    if registered:
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail("Hangar did not register with Formation over plain WebSocket")

                data = b"immutable HTTP attachment\n"
                digest = hashlib.sha256(data).hexdigest()
                uploaded = client.put(urls["file_store"] + f"/files/{digest}/content", content=data)
                assert uploaded.status_code == 201
                attachment = Attachment(hash=digest, filename="report.txt")
                formation = load_settings(paths["formation"], "formation", allow_insecure_http=True)
                await check_files(formation, [attachment])
                hangar = load_settings(paths["hangar"], "hangar", allow_insecure_http=True)
                cache = AttachmentCache(hangar, directory=tmp_path / "cache")
                manifest = await cache.materialize([attachment])
                from pathlib import Path

                assert Path(manifest[0]["path"]).read_bytes() == data
                async with ServiceClient(
                    urls["formation"], "formation", allow_insecure_http=True
                ) as peer:
                    assert peer.meta.service == "formation"
        finally:
            for process in reversed(processes):
                process.terminate()
            for process in reversed(processes):
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            if any(process.returncode not in (0, -15, -9) for process in processes):
                for log in logs:
                    log.seek(0)
                    print(log.read())
