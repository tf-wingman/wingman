"""TLS test services and genuine host/workspace namespaces on one physical test machine."""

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
from pathlib import Path
from uuid import uuid4

import httpx
import tomlkit
from hangar.coding_agent_connector.runtime import OpenCodeRuntime
from wingman_wire.settings import Settings


def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


class NativeFleet:
    def __init__(self, root, database):
        self.root, self.database = root, database
        self.processes, self.logs, self.clients, self.threads, self.nodes = [], [], [], [], []
        self.project = root / "project"
        self.project.mkdir()
        (self.project / "physical-host-marker").write_text("This is not either node workspace.")
        self.cluster_id = uuid4()
        self.certificate, self.key = root / "certificate.pem", root / "tls-key.pem"
        ca, ca_key = root / "ca.pem", root / "ca-key.pem"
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
                "/CN=Wingman native test CA",
                "-addext",
                "basicConstraints=critical,CA:TRUE",
                "-addext",
                "keyUsage=critical,keyCertSign,cRLSign",
                "-keyout",
                str(ca_key),
                "-out",
                str(ca),
            ],
            check=True,
            capture_output=True,
        )
        request, extensions = root / "server.csr", root / "server.ext"
        extensions.write_text(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature,keyEncipherment\n"
            "extendedKeyUsage=serverAuth\n"
            "subjectAltName=DNS:localhost,IP:127.0.0.1\n"
            "subjectKeyIdentifier=hash\n"
            "authorityKeyIdentifier=keyid,issuer\n"
        )
        subprocess.run(
            [
                "openssl",
                "req",
                "-new",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-subj",
                "/CN=localhost",
                "-keyout",
                str(self.key),
                "-out",
                str(request),
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                "openssl",
                "x509",
                "-req",
                "-in",
                str(request),
                "-CA",
                str(ca),
                "-CAkey",
                str(ca_key),
                "-CAcreateserial",
                "-days",
                "1",
                "-extfile",
                str(extensions),
                "-out",
                str(self.certificate),
            ],
            check=True,
            capture_output=True,
        )
        # The same bundle supplies the server chain and this run's trust anchor.
        with self.certificate.open("a") as bundle:
            bundle.write(ca.read_text())
        self.context = ssl.create_default_context(cafile=self.certificate)
        self.identity = root / "client-key"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.identity)], check=True
        )

    def settings(self, service, label, **fields):
        return Settings(
            service=service,
            deployment_id=uuid4(),
            deployment_label=label,
            port=port(),
            path_prefix="/" + service,
            database={"dsn_env": "WINGMAN_NATIVE_FLEET_DSN"},
            tls={
                "certificate": self.certificate,
                "private_key": self.key,
                "ca_file": self.certificate,
            },
            **fields,
        )

    def launch(self, settings, label, *, namespace=None):
        config = self.root / f"{label}.toml"
        config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
        executable = shutil.which("wingman-" + settings.service.replace("_", "-") + "-server")
        assert executable
        command = [executable, "--config", str(config)]
        if namespace:
            helper = Path(__file__).parents[2] / "hangar/tests/support/namespace_host.py"
            command = [
                "unshare",
                "--user",
                "--map-current-user",
                "--uts",
                "--mount",
                "--keep-caps",
                "--fork",
                sys.executable,
                str(helper),
                namespace["hostname"],
                shutil.which("sshd"),
                str(namespace["ssh_config"]),
                executable,
                str(config),
                str(namespace["workspace"]),
                str(self.project),
            ]
        log = (self.root / f"{label}.log").open("w+")
        self.logs.append(log)
        environment = os.environ.copy()
        environment.pop("WINGMAN_TEST_DATABASE_URL", None)
        environment["WINGMAN_NATIVE_FLEET_DSN"] = self.database
        process = subprocess.Popen(
            command, stdout=log, stderr=log, env=environment, start_new_session=True
        )
        self.processes.append(process)
        url = f"https://127.0.0.1:{settings.port}{settings.path_prefix}{settings.api_prefix}"
        client = httpx.Client(base_url=url + "/", verify=self.context, timeout=30)
        self.clients.append(client)
        for _ in range(200):
            if process.poll() is not None:
                log.seek(0)
                raise AssertionError(log.read())
            try:
                if client.get("meta").status_code == 200:
                    return url, client
            except httpx.TransportError:
                pass
            time.sleep(0.05)
        raise AssertionError(f"{label} did not become ready")

    def start(self, *, join_secondary=True):
        self.file_url, self.files = self.launch(
            self.settings(
                "file_store",
                "Fleet File Store",
                storage={"directory": str(self.root / "files")},
            ),
            "file-store",
        )
        self.formation_url, self.formation = self.launch(
            self.settings(
                "formation",
                "Fleet Formation",
                file_store_url=self.file_url,
            ),
            "formation",
        )
        for role in ("main", "secondary"):
            node_id, ssh_port = uuid4(), port()
            hostname = f"wingman-{role}-{node_id.hex[:8]}"
            workspace = self.root / f"{role}-workspace"
            workspace.mkdir()
            (workspace / "node-marker.txt").write_text(role)
            host_key = self.root / f"{role}-host-key"
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(host_key)], check=True
            )
            ssh_config = self.root / f"{role}-sshd.conf"
            ssh_config.write_text(
                f"Port {ssh_port}\nListenAddress 127.0.0.1\nHostKey {host_key}\n"
                f"PidFile {self.root}/{role}.pid\nAuthorizedKeysFile {self.identity}.pub\n"
                "StrictModes no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"
                f"UsePAM no\nAllowUsers {getpass.getuser()}\n"
            )
            node = {
                "id": str(node_id),
                "role": role,
                "hostname": hostname,
                "ssh_config": ssh_config,
                "ssh_port": ssh_port,
                "workspace": workspace,
            }
            settings = self.settings(
                "hangar",
                f"Fleet {role}",
                node_id=node_id,
                cluster_id=self.cluster_id,
                node_role=role,
                ssh_user=getpass.getuser(),
                ssh_host="127.0.0.1",
                ssh_port=ssh_port,
                ssh_identities={"fleet": self.identity},
                formation_url=self.formation_url,
                file_store_url=self.file_url,
                heartbeat_interval=2,
            )
            settings = settings.model_copy(
                update={"https_base": f"https://127.0.0.1:{settings.port}/hangar/api/v1"}
            )
            self.nodes.append(node)
            node["url"], node["client"] = self.launch(settings, role, namespace=node)
            assert node["client"].get("node-identity").json()["host"] == hostname
        self.main, self.secondary = self.nodes
        if not join_secondary:
            return self
        peer = self.main["client"]
        body = {
            "actor": {"kind": "commander"},
            "user": getpass.getuser(),
            "host": "127.0.0.1",
            "port": self.secondary["ssh_port"],
            "identity_ref": "fleet",
            "https_base": self.secondary["url"],
        }
        discovered = peer.post("node-probes", json=body, headers={"Idempotency-Key": "discover"})
        assert discovered.status_code == 200, discovered.text
        body["approved_fingerprint"] = discovered.json()["fingerprint"]
        verified = peer.post("node-probes", json=body, headers={"Idempotency-Key": "verify"})
        assert verified.status_code == 200, verified.text
        joined = peer.post(
            "nodes",
            json={"actor": {"kind": "commander"}, "probe_id": verified.json()["probe_id"]},
            headers={
                "Idempotency-Key": "join",
                "If-Match": peer.get("nodes").json()["membership_etag"],
            },
        )
        assert joined.status_code == 201, joined.text
        return self

    def spawn(self, node, label, code, group, *, project_id=None):
        peer = self.main["client"]
        template = next(
            item for item in peer.get("templates").json()["items"] if item["code"] == code
        )
        selected_group = next(
            item for item in peer.get("groups").json()["items"] if item["base_group"] == group
        )
        body = {
            "actor": {"kind": "commander"},
            "node_id": node["id"],
            "label": label,
            "group_id": selected_group["id"],
            "template_id": template["id"],
            "harness_id": template["recommended_profile"]["id"],
            "workspace": str(self.project),
            "model": "openai/gpt-6.1-terra" if group == "drone" else "openai/gpt-6.1-sol",
            "effort": "low",
        }
        if project_id:
            body["project_id"] = str(project_id)
        response = peer.post("instances", json=body, headers={"Idempotency-Key": label})
        assert response.status_code in (201, 202), response.text
        instance = response.json()
        for _ in range(200):
            instance = peer.get("instances/" + instance["id"]).json()
            if instance["status"] == "idle":
                self.threads.append(instance["thread_ref"])
                return instance
            time.sleep(0.05)
        raise AssertionError(instance)

    def close(self):
        for process in reversed(self.processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        if self.threads:

            async def clean_threads():
                runtime = OpenCodeRuntime()
                try:
                    provider = await runtime.provider(self.project)
                    for thread in self.threads:
                        await provider.rpc.call("session/delete", {"sessionId": thread})
                finally:
                    await runtime.close()

            asyncio.run(clean_threads())
        for client in self.clients:
            client.close()
        for log in self.logs:
            log.close()
