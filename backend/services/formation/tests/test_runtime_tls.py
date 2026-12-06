"""Installed Formation serves a verified TLS WebSocket under its deployment path prefix."""

import asyncio
import json
import os
import shutil
import socket
import ssl
import subprocess
import time
from uuid import uuid4

import httpx
import tomlkit
from websockets.asyncio.client import connect
from wingman_wire.protocol import Register, Registered
from wingman_wire.settings import Settings


def test_real_tls_runtime_registration(database, project_agents, tmp_path):
    agents = project_agents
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
    settings = Settings(
        service="formation",
        deployment_id=uuid4(),
        deployment_label="TLS runtime test",
        port=port,
        path_prefix="/remote",
        database={"dsn_env": "WINGMAN_RUNTIME_TLS_DSN"},
        tls={"certificate": certificate, "private_key": key},
    )
    config = tmp_path / "formation.toml"
    config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
    executable = shutil.which("wingman-formation-server")
    assert executable
    with (tmp_path / "process.log").open("w+") as log:
        process = subprocess.Popen(
            [executable, "--config", str(config)],
            stdout=log,
            stderr=log,
            env=os.environ | {"WINGMAN_RUNTIME_TLS_DSN": database},
        )
        try:
            context = ssl.create_default_context(cafile=certificate)
            with httpx.Client(
                base_url=f"https://127.0.0.1:{port}/remote/", verify=context, timeout=2
            ) as client:
                for _ in range(150):
                    if process.poll() is not None:
                        log.seek(0)
                        raise AssertionError(log.read())
                    try:
                        if client.get("health/ready").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    raise AssertionError("Formation listener did not become ready")

            async def exchange():
                url = f"wss://127.0.0.1:{port}/remote/api/v1/runtime/nodes/{agents.settings.node_id}/connection"
                async with connect(url, ssl=context) as peer:
                    frame = Register(
                        type="register",
                        node_id=agents.settings.node_id,
                        cluster_id=agents.settings.cluster_id,
                        protocol_major=1,
                        registration_id=uuid4(),
                        part=0,
                        final=True,
                        instances=[
                            {
                                "agent_id": agents.drone,
                                "base_group": "drone",
                                "status": "idle",
                                "thread_state": "available",
                            }
                        ],
                    )
                    await peer.send(frame.model_dump_json())
                    response = Registered.model_validate(
                        json.loads(await asyncio.wait_for(peer.recv(), 3))
                    )
                    assert (
                        response.registration_id == frame.registration_id
                        and response.accepted_count == 1
                    )

            asyncio.run(exchange())
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
