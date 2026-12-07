"""Run the same browser journey on an explicitly selected SSH host."""

import json
import shlex
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


def qualify_remote(
    host,
    node,
    executable,
    state,
    source,
    *,
    service="formation",
    artifacts=("remote-browser.json", "remote-trace.zip", "live-reports.png"),
):
    assert service in {"formation", "hangar", "file_store"}, service
    prefix = "/tmp/wingman-" + service + "-web."
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    remote = subprocess.run(
        [*ssh, host, "mktemp -d " + prefix + "XXXXXX"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not remote.startswith(prefix) or len(remote.splitlines()) != 1:
        raise AssertionError("Unexpected remote artifact directory")
    artifact = Path(state["root"]) / "remote"
    artifact.mkdir()
    remote_state = state | {
        "phase": "remote",
        "root": remote,
        "certificate": remote + "/certificate.pem",
    }
    node_path = str(Path(node).parent)
    environment = ["env", f"PATH={node_path}:/usr/bin:/bin:/usr/sbin:/sbin"]
    install = [
        *environment,
        node_path + "/npm",
        "install",
        "--prefix",
        remote,
        "--ignore-scripts",
        "--no-audit",
        "--no-fund",
        "@playwright/test@1.65.2",
    ]
    subprocess.run([*ssh, host, shlex.join(install)], check=True)
    subprocess.run(
        ["scp", "-q", str(source), state["certificate"], host + ":" + remote + "/"],
        check=True,
    )
    # The remote browser and Node fetch use TLS all the way to the services.
    # Loopback-only SSH forwards preserve the certificate's valid hostnames.
    ports = {urlsplit(state["api"]).port, urlsplit(state["web_bases"][service]).port}
    forwards = []
    for port in sorted(ports):
        forwards += ["-R", f"127.0.0.1:{port}:127.0.0.1:{port}"]
    with (artifact / "tunnel.log").open("w") as log:
        tunnel = subprocess.Popen(
            [*ssh, "-N", "-T", "-o", "ExitOnForwardFailure=yes", *forwards, host],
            stdout=log,
            stderr=log,
        )
        try:
            probe = shlex.join(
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
                    remote_state["certificate"],
                    state["api"] + "/meta",
                ]
            )
            checked = subprocess.run(
                [*ssh, host, probe], check=True, capture_output=True, text=True
            )
            assert json.loads(checked.stdout)["service"] == service
            assert tunnel.poll() is None, (
                "Remote forwarding exited before the browser run"
            )
            command = [
                *environment,
                "NODE_EXTRA_CA_CERTS=" + remote_state["certificate"],
                "WINGMAN_BROWSER_EXECUTABLE=" + executable,
                "WINGMAN_FORMATION_ACCEPTANCE=" + json.dumps(remote_state),
                node,
                remote + "/" + source.name,
            ]
            subprocess.run([*ssh, host, shlex.join(command)], check=True)
        finally:
            tunnel.terminate()
            tunnel.wait(timeout=15)
            for name in artifacts:
                subprocess.run(
                    [
                        "scp",
                        "-q",
                        host + ":" + remote + "/" + name,
                        str(artifact / name),
                    ],
                    check=False,
                )
    result = json.loads((artifact / "remote-browser.json").read_text())
    return {
        "ssh_host": host,
        "node_executable": node,
        "browser_executable": executable,
        "remote_artifacts": remote,
        "transport": "HTTPS through loopback-only SSH reverse forwards",
        "journey": result,
    }
