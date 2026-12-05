"""Run the installed service entry points through real TLS listeners."""

import hashlib
import os
import shutil
import socket
import ssl
import subprocess
import time
from uuid import uuid4

import httpx
import pytest
from jsonschema import Draft202012Validator, FormatChecker


@pytest.mark.parametrize("service", ["hangar", "formation", "file_store"])
def test_independent_https_startup(database, tmp_path, service):
    certificate = tmp_path / "certificate.pem"
    key = tmp_path / "key.pem"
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
    config = tmp_path / "service.toml"
    node_settings = (
        (
            f'node_id="{uuid4()}"\ncluster_id="{uuid4()}"\nnode_role="main"\n'
            'ssh_user="test"\nssh_host="localhost"\n'
        )
        if service == "hangar"
        else ""
    )
    config.write_text(
        f'service="{service}"\ndeployment_id="{uuid4()}"\n'
        f'deployment_label="Process test"\nport={port}\npath_prefix="/remote"\n'
        + node_settings
        + '[database]\ndsn_env="WINGMAN_PROCESS_DSN"\n'
        f'[tls]\ncertificate="{certificate}"\nprivate_key="{key}"\n'
    )
    if service == "file_store":
        with config.open("a") as stream:
            stream.write(f'\n[storage]\nbackend="disk"\ndirectory="{tmp_path / "objects"}"\n')
    executable = shutil.which(f"wingman-{service.replace('_', '-')}-server")
    assert executable
    with (tmp_path / "process.log").open("w+") as log:
        process = subprocess.Popen(
            [executable, "--config", str(config)],
            stdout=log,
            stderr=log,
            env=os.environ | {"WINGMAN_PROCESS_DSN": database},
        )
        try:
            with httpx.Client(
                base_url=f"https://127.0.0.1:{port}/remote/",
                verify=ssl.create_default_context(cafile=certificate),
                timeout=2,
            ) as client:
                for _ in range(100):
                    if process.poll() is not None:
                        log.seek(0)
                        pytest.fail(log.read())
                    try:
                        response = client.get("health/ready")
                        if response.status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    pytest.fail("HTTPS listener did not become ready")
                meta = client.get("api/v1/meta")
                assert meta.status_code == 200
                assert meta.json()["service"] == service
                schema = client.get("api/v1/openapi.json").json()
                validator = Draft202012Validator(
                    schema | {"$ref": "#/components/schemas/Meta"}, format_checker=FormatChecker()
                )
                validator.validate(meta.json())
                assert client.get("api/v1/docs").status_code == 200
                if service != "file_store":
                    frames = client.get("api/v1/protocol/schema")
                    assert frames.status_code == 200
                    Draft202012Validator.check_schema(frames.json())
                else:
                    data = b"opening balance\n" * 10000
                    hash = hashlib.sha256(data).hexdigest()
                    route = f"api/v1/files/{hash}/content"
                    assert client.put(route, content=data).status_code == 201
                    download = client.get(route)
                    assert download.content == data
                    assert download.headers["x-content-hash"] == hash
                    assert client.get(f"api/v1/files/{hash}/preview").json()["truncated"]
                    # Drop a real TLS upload after advertising the full byte count.
                    interrupted = b"x" * 4096
                    interrupted_hash = hashlib.sha256(interrupted).hexdigest()
                    context = ssl.create_default_context(cafile=certificate)
                    with socket.create_connection(("127.0.0.1", port)) as connection:
                        with context.wrap_socket(connection, server_hostname="localhost") as secure:
                            headers = (
                                f"PUT /remote/api/v1/files/{interrupted_hash}/content HTTP/1.1\r\n"
                                "Host: localhost\r\n"
                                f"Content-Length: {len(interrupted)}\r\n\r\n"
                            )
                            secure.sendall(headers.encode() + interrupted[:20])
                            for _ in range(100):
                                if list((tmp_path / "objects/.staging").glob("upload-*")):
                                    break
                                time.sleep(0.02)
                            else:
                                pytest.fail("Interrupted upload never reached staging")
                    for _ in range(100):
                        if not list((tmp_path / "objects/.staging").glob("upload-*")):
                            break
                        time.sleep(0.02)
                    assert (
                        client.head(f"api/v1/files/{interrupted_hash}/content").status_code == 404
                    )
                    assert not list((tmp_path / "objects/.staging").glob("upload-*"))
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
