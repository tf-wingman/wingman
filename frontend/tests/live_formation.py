"""Formation web qualification with real services, model turns and immutable artifacts."""

import argparse
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import psycopg
from live_hangar import WebHandler
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from remote_browser import qualify_remote
from wingman_db.migrate import migrate

FRONTEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FRONTEND.parent / "backend/services/formation/tests"))
from native_fleet import NativeFleet
from support.native_review import exercise_review

CLIENTS = {
    "formation": (58441, "/formation-console/"),
    "hangar": (58442, "/hangar-console/"),
    "file_store": (58443, "/files-console/"),
}
WEB_BASES = {
    service: f"https://127.0.0.1:{port}{prefix}"
    for service, (port, prefix) in CLIENTS.items()
}


class FormationFleet(NativeFleet):
    def settings(self, *args, **kwargs):
        return super().settings(
            *args,
            browser_origins=[
                f"https://127.0.0.1:{port}" for port, _ in CLIENTS.values()
            ],
            public_web_bases=WEB_BASES,
            **kwargs,
        )


def reserve_web_port(service, *, dynamic=False):
    reserved = socket.socket()
    reserved.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    port, prefix = CLIENTS[service]
    try:
        reserved.bind(("127.0.0.1", 0 if dynamic else port))
    except BaseException:
        reserved.close()
        raise
    CLIENTS[service] = (reserved.getsockname()[1], prefix)
    WEB_BASES[service] = f"https://127.0.0.1:{reserved.getsockname()[1]}{prefix}"
    return reserved


def start_web(fleet, service):
    port, prefix = CLIENTS[service]
    api = {
        "formation": fleet.formation_url,
        "hangar": fleet.main["url"],
        "file_store": fleet.file_url,
    }[service]
    app = service.replace("_", "-")
    handler = partial(
        WebHandler,
        directory=str(FRONTEND / f"apps/{app}/dist"),
        api_base=api,
        web_prefix=prefix,
    )
    reserved = getattr(fleet, "web_reservations", {}).pop(service, None)
    web = ThreadingHTTPServer(("127.0.0.1", port), handler, bind_and_activate=False)
    if reserved:
        web.socket.close()
        web.socket = reserved
        web.server_address = reserved.getsockname()
        web.server_name = socket.getfqdn(web.server_address[0])
        web.server_port = web.server_address[1]
        web.server_activate()
    else:
        web.server_bind()
        web.server_activate()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(fleet.certificate, fleet.key)
    web.socket = context.wrap_socket(web.socket, server_side=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    return web


def browser_state(fleet, review, phase):
    return {
        "phase": phase,
        "root": str(fleet.root),
        "certificate": str(fleet.certificate),
        "web_bases": WEB_BASES,
        "api": fleet.formation_url,
        "file_api": fleet.file_url,
        "hangar_api": fleet.main["url"],
        "task_id": review["task_id"],
        "project_id": review["project_id"],
    }


def browser(fleet, review, phase):
    state = browser_state(fleet, review, phase)
    subprocess.run(
        ["node", str(FRONTEND / "tests/formation_live.mjs")],
        cwd=FRONTEND,
        env=os.environ
        | {
            "NODE_EXTRA_CA_CERTS": str(fleet.certificate),
            "WINGMAN_FORMATION_ACCEPTANCE": json.dumps(state),
        },
        check=True,
    )
    return json.loads((fleet.root / f"{phase}-browser.json").read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote-host")
    parser.add_argument("--remote-node")
    parser.add_argument("--remote-browser")
    options = parser.parse_args()
    if options.remote_host and not (options.remote_node and options.remote_browser):
        parser.error(
            "Remote qualification requires the host's Node and browser executable paths"
        )
    server = os.environ["WINGMAN_TEST_DATABASE_URL"]
    directory = Path("/srv/build/wingman-implementation")
    directory.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="formation-web-live-", dir=directory))
    print(f"Formation live evidence: {root}", flush=True)
    for service, (_, prefix) in CLIENTS.items():
        subprocess.run(
            [
                "npm",
                "run",
                "build",
                "--workspace",
                "@wingman/" + service.replace("_", "-") + "-web",
                "--",
                "--base=" + prefix,
            ],
            cwd=FRONTEND,
            check=True,
        )
    name = "wingman_formation_web_" + uuid4().hex
    dsn = make_conninfo(**(conninfo_to_dict(server) | {"dbname": name}))
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    fleet, webs = None, []
    try:
        migrate(dsn)
        fleet = FormationFleet(root, dsn)
        fleet.start()
        review_root = root / "review"
        review_root.mkdir()
        review = exercise_review(fleet, dsn, review_root)
        print(f"Real reviewed Task Done: {review['task_id']}", flush=True)
        webs.append(start_web(fleet, "formation"))
        alone = browser(fleet, review, "alone")
        remote = None
        if options.remote_host:
            remote = qualify_remote(
                options.remote_host,
                options.remote_node,
                options.remote_browser,
                browser_state(fleet, review, "remote"),
                FRONTEND / "tests/formation_live.mjs",
            )
        for service in ("hangar", "file_store"):
            webs.append(start_web(fleet, service))
        connected = browser(fleet, review, "connected")
        for web in webs[1:]:
            web.shutdown()
            web.server_close()
        del webs[1:]
        offline = browser(fleet, review, "offline")
        (root / "qualification.json").write_text(
            json.dumps(
                {
                    "scope": "Real services; two host/workspace namespaces on one physical machine",
                    "web_bases": WEB_BASES,
                    "alone": alone,
                    "connected": connected,
                    "offline": offline,
                    "remote": remote,
                },
                indent=2,
            )
        )
        print(f"Formation live qualification passed: {root}", flush=True)
    finally:
        for web in webs:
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
