# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Real PTY read journeys against HTTPS responses shared with Hangar web fixtures."""

import argparse
import copy
import json
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pexpect
from terminal_driver import Terminal

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = json.loads(
    (ROOT / "cli/apps/hangar/tests/fixtures/directory.json").read_text()
)
PREFIX = "/hangar-api/api/v1/"


def wait_wrapped(terminal, text):
    expected = "".join(text.split())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        terminal.pump()
        visible = "".join(terminal.text.replace("│", "").split())
        if expected in visible:
            return
    raise AssertionError(f"Expected wrapped {text!r}\n{terminal.text}")


def coordinates(terminal, text):
    terminal.wait(text)
    for y, row in enumerate(terminal.screen.display):
        if text in row:
            return row.index(text) + 1, y + 1
    raise AssertionError(f"No visible control {text!r}")


def click(terminal, text):
    x, y = coordinates(terminal, text)
    terminal.send(f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m")


def mouse_quit(terminal):
    click(terminal, "[Quit]")
    terminal.process.expect(pexpect.EOF, timeout=5)
    terminal.output += terminal.process.before
    terminal.process.close()
    assert terminal.process.exitstatus == 0, terminal.output
    for mode in ["\x1b[?1049l", "\x1b[?2004l", "\x1b[?25h", "\x1b[?1006l"]:
        assert mode in terminal.output, f"Mode not restored: {mode!r}"


class FixtureServer:
    def __init__(self, certificates):
        self.instances = copy.deepcopy(FIXTURE["instances"])
        self.nodes = copy.deepcopy(FIXTURE["nodes"])
        self.catalogs = {
            name: copy.deepcopy(FIXTURE[name])
            for name in ("groups", "harnesses", "templates")
        }
        self.drop_response = False
        self.writes = []
        self.kind = "hangar"
        self.major = 1
        self.delay = 0
        self.requests = []
        self.history = False
        self.latest = 120
        self.expired = False
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                owner.requests.append((self.command, self.path))
                url = urlsplit(self.path)
                path = url.path.removeprefix(PREFIX)
                query = parse_qs(url.query)
                status = 200
                etag = '"fixture-1"'
                override = (
                    owner.read(path, query) if url.path.startswith(PREFIX) else None
                )
                if not url.path.startswith(PREFIX):
                    status, body = 404, {"message": "Unknown API prefix"}
                elif override is not None:
                    status, body, etag = override
                elif path == "meta":
                    body = FIXTURE["meta"] | {
                        "service": owner.kind,
                        "api_major": owner.major,
                    }
                elif path in owner.catalogs:
                    body = owner.catalog_page(path, query)
                elif path.split("/")[0] in owner.catalogs:
                    collection, record_id = path.split("/", 1)
                    body = next(
                        (
                            item
                            for item in owner.catalogs[collection]["items"]
                            if item["id"] == record_id
                        ),
                        None,
                    )
                    if body is None:
                        status, body = (
                            404,
                            {
                                "code": "unknown_record",
                                "message": "Definition unavailable",
                            },
                        )
                    else:
                        etag = f'"definition-{body.get("revision", 1)}"'
                elif path == "nodes":
                    time.sleep(owner.delay)
                    body = owner.nodes
                elif path.startswith("nodes/"):
                    item = next(
                        (
                            node
                            for node in owner.nodes["items"]
                            if node["id"] == path.split("/")[1]
                        ),
                        None,
                    )
                    status, body = (
                        (200, item)
                        if item
                        else (
                            404,
                            {"code": "unknown_record", "message": "Node not found"},
                        )
                    )
                elif path == "instances":
                    items = [
                        row
                        for row in owner.instances["items"]
                        if all(
                            not query.get(key) or query[key][0] == expected
                            for key, expected in (
                                ("node_id", row["node"]["id"]),
                                ("status", row["status"]),
                                ("group_id", row["group"]["id"]),
                                ("template_id", row["template"]["id"]),
                            )
                        )
                    ]
                    body = owner.instances | {"items": items}
                elif path == "conversations":
                    agent = FIXTURE["instances"]["items"][1]
                    body = {
                        "items": [
                            {
                                "id": agent["conversation_id"],
                                "agent": {"id": agent["id"], "label": agent["label"]},
                                "node": agent["node"],
                                "latest_at": "2026-12-06T03:00:00Z",
                                "latest_sequence": owner.latest,
                                "matching_anchors": [
                                    {
                                        "entry_id": f"entry-{sequence}",
                                        "sequence": sequence,
                                    }
                                    for sequence in ([60, 61] if query.get("q") else [])
                                ],
                            }
                        ],
                        "next_cursor": None,
                        "snapshot": "snapshot",
                        "as_of": "2026-12-06T03:00:00Z",
                    }
                elif path.startswith("conversations/") and path.endswith("/entries"):
                    status, body = owner.entries(query)
                else:
                    status, body = (
                        404,
                        {
                            "code": "unknown_record",
                            "message": "Fixture record unavailable",
                        },
                    )
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("ETag", etag)
                self.end_headers()
                try:
                    self.wfile.write(data)
                except BrokenPipeError, ConnectionResetError:
                    pass

            def write_command(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                path = urlsplit(self.path).path.removeprefix(PREFIX)
                headers = {key.lower(): value for key, value in self.headers.items()}
                owner.writes.append((self.command, path, body, headers))
                status, result = owner.command(self.command, path, body, headers)
                if owner.drop_response:
                    owner.drop_response = False
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                data = json.dumps(result).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except BrokenPipeError, ConnectionResetError, ssl.SSLError:
                    pass

            do_POST = write_command
            do_PATCH = write_command
            do_DELETE = write_command

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(
            certificates / "certificate.pem", certificates / "key.pem"
        )
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.base = f"https://127.0.0.1:{self.server.server_port}{PREFIX.rstrip('/')}"

    def read(self, path, query):
        return None

    def catalog_page(self, path, query):
        return self.catalogs[path]

    def command(self, method, path, body, headers):
        return 404, {"code": "unknown_record", "message": "Fixture command unavailable"}

    def entry(self, sequence):
        text = "CLI_LITERAL_RESULT\nExact stored text 界 é\n\nRepeated stored line."
        if self.history:
            text = "Repeated stored message.\n  spacing preserved <script>alert(1)</script>"
            if sequence == 61:
                text += (
                    "\n"
                    + "\n".join(
                        f"line-{index:04} · literal 界 é 🛰️ content"
                        for index in range(200)
                    )
                    + "\nTAIL_OF_LONG_ENTRY\x1b]2;UNSAFE_WINDOW_TITLE\x07"
                )
        return {
            "id": f"entry-{sequence}",
            "sequence": sequence,
            "kind": "question" if sequence == 60 else "result",
            "at": "2026-12-06T03:00:00Z",
            "actor": {"kind": "agent", "id": FIXTURE["instances"]["items"][1]["id"]},
            "actor_label": "Ended reviewer",
            "text": text,
            "attachments": (
                [{"hash": "a" * 64, "filename": "Ledger <final>.pdf"}]
                if sequence == 60
                else []
            ),
            "task_ref": (
                {
                    "task_id": "019b2a9e-c600-7000-8000-000000000601",
                    "entry_id": "019b2a9e-c600-7000-8000-000000000602",
                }
                if sequence == 60
                else None
            ),
        }

    def entries(self, query):
        maximum = self.latest
        limit = int(query.get("limit", ["50"])[0])
        start, end = maximum, maximum
        if self.history:
            start = max(1, maximum - limit + 1)
            if query.get("around"):
                start = min(
                    max(1, int(query["around"][0]) - limit // 2),
                    max(1, maximum - limit + 1),
                )
            if query.get("cursor"):
                if self.expired:
                    self.expired = False
                    return 410, {
                        "code": "cursor_expired",
                        "message": "Transcript snapshot expired",
                    }
                direction, anchor, frozen = query["cursor"][0].split("-")
                maximum = int(frozen)
                start = (
                    max(1, int(anchor) - limit)
                    if direction == "before"
                    else int(anchor) + 1
                )
                end = (
                    int(anchor) - 1
                    if direction == "before"
                    else min(maximum, start + limit - 1)
                )
            else:
                end = min(maximum, start + limit - 1)
        return 200, {
            "items": [self.entry(sequence) for sequence in range(start, end + 1)],
            "previous_cursor": f"before-{start}-{maximum}"
            if start > 1 and self.history
            else None,
            "next_cursor": f"after-{end}-{maximum}" if end < maximum else None,
            "as_of": "2026-12-06T03:00:00Z",
            "snapshot": "snapshot",
        }

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument(
        "--certificates",
        type=Path,
        default=Path("/srv/build/wingman-implementation/web"),
    )
    parser.add_argument("--report", type=Path, required=True)
    arguments = parser.parse_args()
    subprocess.run(["node", "tests/prepare.mjs"], cwd=ROOT / "frontend", check=True)
    with (
        FixtureServer(arguments.certificates) as server,
        tempfile.TemporaryDirectory() as temporary,
    ):
        command = [
            "--url",
            server.base,
            "--ca-file",
            str(arguments.certificates / "ca.pem"),
            "--config",
            str(Path(temporary) / "profiles.toml"),
            "--no-mouse",
        ]
        terminal = Terminal(arguments.binary.resolve(), command)
        try:
            terminal.wait("owner@endurance")
            terminal.send("\x1b[B\x1b[B\r")
            terminal.wait("Reachability: offline")
            terminal.send("i")
            terminal.wait("Idle worker")
            terminal.wait("Ended reviewer")
            terminal.send("\x1b[B\r")
            terminal.wait("Ended reviewer")
            terminal.send("\x1b[F")
            terminal.wait("native-ended-thread")
            terminal.resize(160, 48)
            terminal.wait("native-ended-thread")
            terminal.send("c")
            terminal.wait("CLI_LITERAL_RESULT")
            terminal.wait("Exact stored text")
            terminal.resize(80, 24)
            terminal.wait("CLI_LITERAL_RESULT")
            terminal.send("\x1b")
            terminal.wait("Ended reviewer")
            terminal.quit()
        finally:
            terminal.close()
        assert all(method == "GET" for method, _ in server.requests)
        assert any("node_id=" in path for _, path in server.requests)
        assert any("/entries?" in path for _, path in server.requests)
        terminal = Terminal(arguments.binary.resolve(), command[:-1])
        try:
            click(terminal, "owner@endurance")
            terminal.wait("Reachability: offline")
            click(terminal, "[i Instances]")
            click(terminal, "Ended reviewer")
            click(terminal, "[c Conversation]")
            terminal.wait("CLI_LITERAL_RESULT")
            click(terminal, "[Back]")
            terminal.wait("Ended reviewer")
            mouse_quit(terminal)
        finally:
            terminal.close()
        for kind, major in [("formation", 1), ("hangar", 2)]:
            server.kind, server.major = kind, major
            server.requests.clear()
            terminal = Terminal(arguments.binary.resolve(), command)
            try:
                wait_wrapped(terminal, f"reported {kind} API {major}")
                assert all(path.endswith("/meta") for _, path in server.requests)
                terminal.quit()
            finally:
                terminal.close()
        server.kind, server.major = "hangar", 1
        server.delay = 0.5
        terminal = Terminal(arguments.binary.resolve(), command)
        try:
            terminal.wait("Nodes")
            terminal.send("?")
            terminal.wait("Hangar controls", timeout=0.4)
            terminal.send("\x1b")
            terminal.wait("owner@endurance")
            terminal.quit()
        finally:
            terminal.close()
        arguments.report.parent.mkdir(parents=True, exist_ok=True)
        arguments.report.write_text(
            json.dumps(
                {
                    "scope": "HTTPS fixture and real PTY, not native agent execution",
                    "keyboard_read_path": True,
                    "mouse_read_path": True,
                    "unsupported_major_guard": True,
                    "delayed_read_local_navigation": True,
                    "wrong_service_guard": True,
                    "terminal_modes_restored": True,
                },
                indent=2,
            )
        )
    print(f"Hangar read acceptance: {arguments.report}")


if __name__ == "__main__":
    main()
