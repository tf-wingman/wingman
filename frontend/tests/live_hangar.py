"""Browser acceptance against genuine SSH/host/workspace namespaces on one machine."""

import argparse
import asyncio
import json
import os
import shlex
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import psycopg
from hangar.coding_agent_connector.codex import Codex
from hangar.coding_agent_connector.runtime import OpenCodeRuntime
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from wingman_db.migrate import migrate
from wingman_wire.settings import load_settings

FRONTEND = Path(__file__).resolve().parents[1]
BACKEND = FRONTEND.parent / "backend"
sys.path.insert(0, str(BACKEND / "services/formation/tests"))
from native_fleet import NativeFleet  # noqa: E402

ORIGIN = "https://127.0.0.1:58433"
WEB_BASE = ORIGIN + "/hangar-console/"


class WebFleet(NativeFleet):
    def __init__(self, *args):
        super().__init__(*args)
        self.codex_threads = []

    def settings(self, *args, **kwargs):
        return super().settings(*args, browser_origins=[ORIGIN], **kwargs)

    def close(self):
        try:
            super().close()
        finally:
            if self.codex_threads:

                async def cleanup():
                    provider = await Codex.start(self.project)
                    try:
                        for thread in self.codex_threads:
                            await provider.rpc.call("thread/delete", {"threadId": thread})
                    finally:
                        await provider.close()

                asyncio.run(cleanup())


class WebHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, api_base, web_prefix="/hangar-console/", **kwargs):
        self.api_base = api_base
        self.web_prefix = web_prefix
        super().__init__(*args, **kwargs)

    def log_message(self, *_):
        pass

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if not path.startswith(self.web_prefix):
            self.send_error(404)
            return
        relative = path.removeprefix(self.web_prefix)
        if relative == "config.js":
            body = f"window.WINGMAN_CONFIG = {json.dumps({'apiBase': self.api_base})};".encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        root = Path(self.directory).resolve()
        candidate = (root / relative).resolve()
        if not candidate.is_relative_to(root):
            self.send_error(404)
            return
        self.path = "/" + relative if candidate.is_file() else "/index.html"
        super().do_GET()


def browser(fleet, phase, **extra):
    state = {
        "phase": phase,
        "web_base": WEB_BASE,
        "certificate": str(fleet.certificate),
        "root": str(fleet.root),
        "main": {key: fleet.main[key] for key in ("id", "url", "hostname", "ssh_port")},
        "secondary": {key: fleet.secondary[key] for key in ("id", "url", "hostname", "ssh_port")},
        **extra,
    }
    environment = os.environ | {
        "NODE_EXTRA_CA_CERTS": str(fleet.certificate),
        "WINGMAN_HANGAR_ACCEPTANCE": json.dumps(state),
    }
    subprocess.run(
        ["node", str(FRONTEND / "tests/hangar_live.mjs")],
        cwd=FRONTEND,
        env=environment,
        check=True,
    )
    return json.loads((fleet.root / f"{phase}-browser.json").read_text())


def native_work(fleet, manager, creator, project_id, codex_harness):
    peer = fleet.main["client"]
    worker = fleet.spawn(fleet.secondary, "Web OpenCode worker", "backend_developer", "drone")
    template = next(
        row for row in peer.get("templates").json()["items"] if row["code"] == "backend_developer"
    )
    group = next(row for row in peer.get("groups").json()["items"] if row["base_group"] == "drone")
    created = peer.post(
        "instances",
        headers={"Idempotency-Key": "web-codex-worker"},
        json={
            "actor": {"kind": "commander"},
            "node_id": fleet.main["id"],
            "label": "Web Codex worker",
            "group_id": group["id"],
            "template_id": template["id"],
            "harness_id": codex_harness,
            "workspace": str(fleet.project),
            "model": "gpt-6.1-terra",
            "effort": "low",
        },
    )
    assert created.status_code in (201, 202), created.text
    codex = created.json()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        codex = peer.get("instances/" + codex["id"]).json()
        if codex["status"] == "idle":
            break
        time.sleep(0.1)
    assert codex["status"] == "idle", codex
    fleet.codex_threads.append(codex["thread_ref"])
    tasks = []
    for instance, node, marker in [
        (worker, fleet.secondary, "WEB_OPENCODE_ACCEPTED"),
        (codex, fleet.main, "WEB_CODEX_ACCEPTED"),
    ]:
        task = fleet.formation.post(
            "tasks",
            headers={"Idempotency-Key": marker},
            json={
                "actor": {"kind": "agent", "id": manager["id"]},
                "creator_id": manager["id"],
                "project_id": str(project_id),
                "assignee_id": instance["id"],
                "tester_id": None,
                "fixer_id": None,
                "related_task_ids": [],
                "payload": {
                    "title": marker,
                    "description": (
                        "Use a shell tool to run this exact installed-Python command: "
                        f"{shlex.quote(sys.executable)} -c "
                        "'import socket; print(socket.gethostname())'. "
                        "Do not read or change any files. "
                        "Return a successful task outcome with comment containing "
                        f"{marker} and the exact hostname output."
                    ),
                    "attachments": [],
                },
            },
        )
        assert task.status_code == 201, task.text
        task_id = task.json()["task_id"]
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            detail = fleet.formation.get("tasks/" + task_id).json()
            if detail["status"] in ("done", "failed", "blocked", "paused"):
                break
            time.sleep(0.25)
        history = fleet.formation.get(f"tasks/{task_id}/history").json()["items"]
        transcript = peer.get(f"conversations/{instance['conversation_id']}/entries").json()
        (fleet.root / f"{marker}-evidence.json").write_text(
            json.dumps({"detail": detail, "history": history, "transcript": transcript}, indent=2)
        )
        assert detail["status"] == "done", (detail["status"], history[-1])
        assert marker in history[-1]["payload"]["comment"], history
        assert node["hostname"] in history[-1]["payload"]["comment"], history
        tasks.append({"id": task_id, "marker": marker, "instance": instance})
        print(f"Real {instance['connector']} Task completed: {task_id}", flush=True)
    return {"tasks": tasks, "worker": worker, "codex": codex, "creator": creator}


def lose_worker_thread(fleet, worker):
    """End a genuine instance by confirmed thread loss, then inspect its retained history."""
    process = fleet.processes[-1]
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()

    async def delete():
        runtime = OpenCodeRuntime()
        try:
            provider = await runtime.provider(fleet.project)
            await provider.rpc.call("session/delete", {"sessionId": worker["thread_ref"]})
        finally:
            await runtime.close()

    asyncio.run(delete())
    fleet.threads.remove(worker["thread_ref"])
    settings = load_settings(fleet.root / "secondary.toml", "hangar")
    node = fleet.secondary
    node["url"], node["client"] = fleet.launch(settings, "secondary-restart", namespace=node)
    current = node["client"].get("instances/" + worker["id"])
    result = node["client"].patch(
        f"instances/{worker['id']}/settings",
        headers={"Idempotency-Key": "confirm-web-thread-loss", "If-Match": current.headers["ETag"]},
        json={"actor": {"kind": "commander"}, "effort": "low"},
    )
    assert result.status_code == 409 and result.json()["code"] == "thread_lost", result.text
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        with psycopg.connect(fleet.database) as connection:
            reported = connection.execute(
                "SELECT l.reported_at FROM hangar.thread_loss l "
                "JOIN hangar.thread_binding b ON b.id=l.thread_binding_id "
                "WHERE b.instance_id=%s",
                (worker["id"],),
            ).fetchone()
        if reported and reported[0]:
            return node["client"].get("instances/" + worker["id"]).json()
        time.sleep(0.1)
    raise AssertionError("Formation did not acknowledge the confirmed thread loss")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--membership-only", action="store_true")
    options = parser.parse_args()
    server = os.environ["WINGMAN_TEST_DATABASE_URL"]
    directory = Path("/srv/build/wingman-implementation")
    directory.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="hangar-web-live-", dir=directory))
    name = "wingman_hangar_web_" + uuid4().hex
    dsn = make_conninfo(**(conninfo_to_dict(server) | {"dbname": name}))
    subprocess.run(
        [
            "npm",
            "run",
            "build",
            "--workspace",
            "@wingman/hangar-web",
            "--",
            "--base=/hangar-console/",
        ],
        cwd=FRONTEND,
        check=True,
    )
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    fleet, web = None, None
    try:
        migrate(dsn)
        fleet = WebFleet(root, dsn).start(join_secondary=False)
        handler = partial(
            WebHandler,
            directory=str(FRONTEND / "apps/hangar/dist"),
            api_base=fleet.main["url"],
        )
        web = ThreadingHTTPServer(("127.0.0.1", 58433), handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(fleet.certificate, fleet.key)
        web.socket = context.wrap_socket(web.socket, server_side=True)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        membership = browser(fleet, "membership")
        assert membership["secondary_id"] == fleet.secondary["id"]
        if options.membership_only:
            (root / "qualification.json").write_text(
                json.dumps(
                    {
                        "scope": "two host/workspace namespaces on one physical machine",
                        "web_base": WEB_BASE,
                        "membership": membership,
                    },
                    indent=2,
                )
            )
            print(f"Hangar web membership artifacts: {root}", flush=True)
            return
        creator = fleet.spawn(fleet.main, "Web Coordinator", "hangar_administrator", "coordinator")
        coordinator = fleet.spawn(
            fleet.secondary, "Web Secondary Coordinator", "hangar_administrator", "coordinator"
        )
        project_id = uuid4()
        manager = fleet.spawn(
            fleet.main,
            "Web Project Manager",
            "project_manager",
            "project_manager",
            project_id=project_id,
        )
        project = fleet.formation.post(
            "projects",
            headers={"Idempotency-Key": "web-project"},
            json={
                "actor": {"kind": "agent", "id": creator["id"]},
                "project_id": str(project_id),
                "name": "Hangar web acceptance",
                "workspace": str(fleet.project),
                "project_manager_id": manager["id"],
                "resources": [],
            },
        )
        assert project.status_code == 201, project.text
        probed = fleet.main["client"].post(
            "coding-tools/codex/probes",
            headers={"Idempotency-Key": "web-codex-probe"},
            json={"actor": {"kind": "commander"}},
        )
        assert probed.status_code == 201, probed.text
        template = next(
            row
            for row in fleet.main["client"].get("templates").json()["items"]
            if row["code"] == "backend_developer"
        )
        catalog = browser(fleet, "catalog", harness_id=template["recommended_profile"]["id"])
        work = native_work(fleet, manager, creator, project_id, catalog["codex_harness_id"])
        inspected = browser(fleet, "inspection", work=work, coordinator=coordinator)
        ended = lose_worker_thread(fleet, work["worker"])
        assert ended["status"] == "ended"
        retired = browser(fleet, "retirement", worker=ended, coordinator=coordinator)
        (root / "qualification.json").write_text(
            json.dumps(
                {
                    "scope": "two host/workspace namespaces on one physical machine",
                    "web_base": WEB_BASE,
                    "membership": membership,
                    "catalog": catalog,
                    "work": work,
                    "inspection": inspected,
                    "retirement": retired,
                },
                indent=2,
            )
        )
        print(f"Hangar web acceptance artifacts: {root}", flush=True)
    finally:
        if web:
            web.shutdown()
            web.server_close()
        try:
            if fleet:
                fleet.close()
        finally:
            with psycopg.connect(server, autocommit=True) as connection:
                connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
                )


if __name__ == "__main__":
    main()
