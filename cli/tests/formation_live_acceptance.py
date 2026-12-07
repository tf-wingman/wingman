"""Qualify Formation's installed terminal against actual services and its web client.

Use the backend uv workspace with pexpect and pyte. Every service, model thread,
database, browser, proxy and profile belongs to this disposable run.
"""

import argparse
import hashlib
import json
import os
import select
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from formation_config_acceptance import applied, edit, review
from formation_live_reader import capture, navigate, read
from formation_remote_acceptance import qualify_remote
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from terminal_driver import Terminal
from wingman_db.migrate import migrate

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frontend/tests"))
from live_formation import FRONTEND, FormationFleet, browser_state, start_web
from support.native_review import exercise_review


class RecordedAPI:
    """TLS forwarding observer: all responses still come from the actual service."""

    def __init__(self, fleet, upstream=None):
        self.records = []
        base = upstream or fleet.formation_url
        prefix = urlsplit(base).path.rstrip("/") + "/"
        self.peer = httpx.Client(
            base_url=base.rstrip("/") + "/", verify=fleet.context, timeout=30
        )
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.forward()

            def do_PATCH(self):
                self.forward()

            def forward(self):
                assert self.path.startswith(prefix), self.path
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                response = owner.peer.request(
                    self.command,
                    self.path[len(prefix) :],
                    content=body,
                    headers={
                        key: value
                        for key, value in self.headers.items()
                        if key.lower() not in {"host", "content-length", "connection"}
                    },
                )
                owner.records.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "status": response.status_code,
                        "body": response.json()
                        if "application/json"
                        in response.headers.get("Content-Type", "")
                        else {
                            "bytes": len(response.content),
                            "hash": hashlib.sha256(response.content).hexdigest(),
                        },
                        "request": json.loads(body) if body else None,
                    }
                )
                self.send_response(response.status_code)
                for key, value in response.headers.items():
                    if key.lower() not in {
                        "content-length",
                        "content-encoding",
                        "transfer-encoding",
                        "connection",
                    }:
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(response.content)))
                self.end_headers()
                self.wfile.write(response.content)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(fleet.certificate, fleet.key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"https://127.0.0.1:{self.server.server_port}{prefix.rstrip('/')}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.peer.close()


def browser_reply(process):
    assert select.select([process.stdout], [], [], 30)[0], (
        "Browser bridge did not reply"
    )
    line = process.stdout.readline()
    assert line, f"Browser bridge exited: {process.poll()}"
    return json.loads(line)


def browser_command(process, command):
    process.stdin.write(json.dumps(command) + "\n")
    process.stdin.flush()


def qualify(binary, fleet, outcome, observer, start_browser):
    root = fleet.root / "cli"
    root.mkdir()
    browser, log = None, None
    terminal = Terminal(
        binary,
        [
            "--url",
            observer.url,
            "--ca-file",
            str(fleet.certificate),
            "--config",
            str(root / "profile.toml"),
        ],
        columns=240,
        rows=48,
    )
    try:
        result = read(
            terminal,
            root,
            observer.url,
            fleet.certificate,
            outcome["task_id"],
            outcome["project_id"],
        )
        assert all(
            row["method"] == "GET" and row["status"] == 200 for row in observer.records
        )
        boards = [row["body"] for row in observer.records if "/board?" in row["path"]]
        snapshot = result["report"]["snapshot"]
        drill = [board for board in boards if board["snapshot"] == snapshot]
        assert drill and {
            task["id"]
            for board in drill
            for lane in board["lanes"]
            for task in lane["items"]
        } == {outcome["task_id"]}, drill
        start_browser()
        state = browser_state(fleet, outcome, "cli") | {
            "root": str(root),
            "report": result["report"],
            "task_ids": [outcome["task_id"]],
        }
        log = (root / "browser.log").open("w")
        browser = subprocess.Popen(
            ["node", str(FRONTEND / "tests/formation_cli_live.mjs")],
            cwd=FRONTEND,
            env=os.environ
            | {
                "NODE_EXTRA_CA_CERTS": str(fleet.certificate),
                "WINGMAN_FORMATION_ACCEPTANCE": json.dumps(state),
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
        )
        web = browser_reply(browser)
        assert web["ready"] and web["report"] == result["report"], web
        initial = fleet.formation.get("config").json()
        original = next(
            row["effective"]
            for row in initial["settings"]
            if row["key"] == "dispatch_concurrency"
        )
        navigate(terminal, "Config")
        terminal.wait(f"Effective: {original} turns")
        edit(terminal, 12)
        review(terminal, initial["revision"])
        browser_command(browser, {"action": "apply", "value": 10})
        assert browser_reply(browser) == {"applied": 10}
        terminal.send("a")
        terminal.wait("Draft retained")
        terminal.wait("Effective: 10 turns")
        terminal.wait("Draft: 12 turns")
        capture(terminal, root, "web-conflict")
        review(terminal, initial["revision"] + 1)
        terminal.send("a")
        applied(terminal, initial["revision"] + 2)
        terminal.wait("Effective: 12 turns")
        capture(terminal, root, "config-applied")
        current = fleet.formation.get("config").json()
        assert current["revision"] == initial["revision"] + 2
        assert (
            next(
                row["effective"]
                for row in current["settings"]
                if row["key"] == "dispatch_concurrency"
            )
            == 12
        )
        edit(terminal, original)
        review(terminal, current["revision"])
        terminal.send("a")
        applied(terminal, current["revision"] + 1)
        browser_command(browser, {"action": "close"})
        browser.communicate(timeout=15)
        assert browser.returncode == 0
        writes = [row for row in observer.records if row["method"] != "GET"]
        assert [row["status"] for row in writes] == [412, 200, 200], writes
        assert all(
            row["path"].endswith("/config")
            and row["request"]["changes"].keys() == {"dispatch_concurrency"}
            for row in writes
        ), writes
        result.update(
            web_same_snapshot=True,
            actual_web_config_conflict=True,
            config_revisions=[
                initial["revision"],
                current["revision"],
                current["revision"] + 1,
            ],
        )
        terminal.quit()
        return result
    finally:
        capture(terminal, root, "last")
        terminal.close()
        if browser and browser.poll() is None:
            browser.kill()
            browser.communicate()
        if log:
            log.close()
        (root / "requests.json").write_text(json.dumps(observer.records, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--remote-host")
    parser.add_argument("--remote-binary")
    args = parser.parse_args()
    if args.remote_host and not args.remote_binary:
        parser.error("Remote qualification requires the host's native binary path")
    server = os.environ["WINGMAN_TEST_DATABASE_URL"]
    root = Path(
        tempfile.mkdtemp(
            prefix="formation-cli-live-", dir="/srv/build/wingman-implementation"
        )
    )
    print(f"Formation CLI actual-service evidence: {root}", flush=True)
    subprocess.run(
        [
            "npm",
            "run",
            "build",
            "--workspace",
            "@wingman/formation-web",
            "--",
            "--base=/formation-console/",
        ],
        cwd=FRONTEND,
        check=True,
    )
    name = "wingman_formation_cli_" + uuid4().hex
    dsn = make_conninfo(**(conninfo_to_dict(server) | {"dbname": name}))
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    fleet, web, observer = None, None, None
    try:
        migrate(dsn)
        fleet = FormationFleet(root, dsn)
        fleet.start()
        evidence = root / "review"
        evidence.mkdir()
        outcome = exercise_review(fleet, dsn, evidence)
        print(f"Real six-turn Task Done: {outcome['task_id']}", flush=True)
        observer = RecordedAPI(fleet)

        def start_browser():
            nonlocal web
            web = start_web(fleet, "formation")

        result = qualify(args.binary.resolve(), fleet, outcome, observer, start_browser)
        remote = None
        if args.remote_host:
            before = len(observer.records)
            remote = qualify_remote(
                args.remote_host,
                args.remote_binary,
                observer.url,
                fleet.certificate,
                outcome["task_id"],
                outcome["project_id"],
                root / "remote",
            )
            remote_records = observer.records[before:]
            assert remote_records and all(
                row["method"] == "GET" for row in remote_records
            )
            (root / "remote/requests.json").write_text(
                json.dumps(remote_records, indent=2)
            )
        (root / "qualification.json").write_text(
            json.dumps(
                {
                    "scope": "Actual services; two isolated node namespaces on one physical runtime host",
                    "cli": result,
                    "remote": remote,
                    "other_web_clients_started": False,
                },
                indent=2,
            )
        )
        print(f"Formation CLI actual-service qualification passed: {root}", flush=True)
    finally:
        if observer:
            observer.close()
        if web:
            web.shutdown()
            web.server_close()
        try:
            if fleet:
                fleet.close()
        finally:
            with psycopg.connect(server, autocommit=True) as connection:
                connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                        sql.Identifier(name)
                    )
                )


if __name__ == "__main__":
    main()
