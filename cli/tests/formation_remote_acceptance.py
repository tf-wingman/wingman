"""Run the real-service Task reader on a selected host's native installed binary."""

import json
import shlex
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


def qualify_remote(
    host,
    binary,
    url,
    certificate,
    task_id,
    project_id,
    evidence,
    *,
    service="formation",
    conversation_id=None,
):
    assert service in {"formation", "hangar", "file_store"}, service
    prefix = "/tmp/wingman-" + service + "-live."
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    root = subprocess.run(
        [*ssh, host, "mktemp -d " + prefix + "XXXXXX"],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    ).stdout.strip()
    assert root.startswith(prefix) and len(root.splitlines()) == 1, root
    evidence.mkdir()
    source = Path(__file__).parent
    names = ["formation_live_reader.py", "terminal_driver.py"]
    if service != "formation":
        names += [
            "live_service_reader.py",
            "file_store_acceptance.py",
            "fault_proxy.py",
        ]
    subprocess.run(
        [
            "scp",
            "-q",
            *[str(source / name) for name in names],
            str(certificate),
            host + ":" + root + "/",
        ],
        check=True,
        timeout=30,
    )
    ca = root + "/" + Path(certificate).name
    port = urlsplit(url).port
    with (evidence / "tunnel.log").open("w") as log:
        tunnel = subprocess.Popen(
            [
                *ssh,
                "-N",
                "-T",
                "-o",
                "ExitOnForwardFailure=yes",
                "-R",
                f"127.0.0.1:{port}:127.0.0.1:{port}",
                host,
            ],
            stdout=log,
            stderr=log,
        )
        try:
            metadata = subprocess.run(
                [
                    *ssh,
                    host,
                    shlex.join(
                        [
                            "curl",
                            "--fail",
                            "--silent",
                            "--show-error",
                            "--retry",
                            "8",
                            "--retry-connrefused",
                            "--retry-delay",
                            "1",
                            "--max-time",
                            "10",
                            "--cacert",
                            ca,
                            url + "/meta",
                        ]
                    ),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
            meta = json.loads(metadata.stdout)
            assert meta["service"] == service, meta
            assert tunnel.poll() is None, (
                "SSH forwarding exited before client qualification"
            )
            version = subprocess.run(
                [*ssh, host, shlex.join([binary, "--version"])],
                check=True,
                capture_output=True,
                text=True,
                timeout=20,
            ).stdout.strip()
            command = [
                "env",
                f"PATH={Path(binary).parent}:/usr/bin:/bin:/usr/sbin:/sbin",
                "/opt/homebrew/bin/uv",
                "run",
                "--python",
                "3.15",
                "--script",
                root
                + (
                    "/formation_live_reader.py"
                    if service == "formation"
                    else "/live_service_reader.py"
                ),
                "--binary",
                binary,
                "--url",
                url,
                "--ca-file",
                ca,
                "--report-directory",
                root + "/result",
            ]
            if service == "formation":
                command += ["--task-id", task_id, "--project-id", project_id]
            else:
                command += ["--service", service]
                if service == "hangar":
                    assert conversation_id, "Hangar requires the Tester Conversation ID"
                    command += [
                        "--task-id",
                        task_id,
                        "--conversation-id",
                        conversation_id,
                    ]
            with (evidence / "client.log").open("w") as client_log:
                subprocess.run(
                    [*ssh, host, shlex.join(command)],
                    check=True,
                    stdout=client_log,
                    stderr=client_log,
                    timeout=180,
                )
        finally:
            tunnel.terminate()
            tunnel.wait(timeout=15)
            subprocess.run(
                ["scp", "-q", "-r", host + ":" + root + "/result", str(evidence)],
                check=False,
                timeout=30,
            )
    result = json.loads((evidence / "result/qualification.json").read_text())
    return {
        "host": host,
        "binary": binary,
        "version": version,
        "remote_root": root,
        "api_url": url,
        "transport": "Verified HTTPS through a loopback-only SSH reverse forward",
        "metadata": meta,
        "reader": result,
    }
