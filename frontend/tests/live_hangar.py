"""Browser acceptance against genuine SSH/host/workspace namespaces on one machine."""

import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from wingman_db.migrate import migrate

FRONTEND = Path(__file__).resolve().parents[1]
BACKEND = FRONTEND.parent / "backend"
sys.path.insert(0, str(BACKEND / "services/formation/tests"))
from native_fleet import NativeFleet  # noqa: E402

ORIGIN = "https://127.0.0.1:58433"
WEB_BASE = ORIGIN + "/hangar-console/"


class WebFleet(NativeFleet):
    def settings(self, *args, **kwargs):
        return super().settings(*args, browser_origins=[ORIGIN], **kwargs)


class WebHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, api_base, **kwargs):
        self.api_base = api_base
        super().__init__(*args, **kwargs)

    def log_message(self, *_):
        pass

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if not path.startswith("/hangar-console/"):
            self.send_error(404)
            return
        relative = path.removeprefix("/hangar-console/")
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


def main():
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
