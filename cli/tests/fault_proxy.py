"""HTTPS acceptance proxy. Faults stay outside production service code."""

import json
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx


class FaultProxy:
    def __init__(self, upstream, certificates):
        self.upstream = upstream.rstrip("/")
        self.directory = Path(certificates)
        self.delay = 0
        self.chunk_delay = 0
        self.corrupt_content = False
        self.drop_next_patch = False
        self.wrong_service = False
        self.stale_config = None
        self.fail_reads = False
        self.commands = []
        self.requests = []
        self.client = httpx.Client(
            verify=ssl.create_default_context(cafile=str(self.directory / "ca.pem"))
        )
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_GET(self):
                self.forward()

            def do_PATCH(self):
                self.forward()

            def forward(self):
                path = self.path.removeprefix("/proxy")
                owner.requests.append(path)
                data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                headers = {
                    key: value
                    for key, value in self.headers.items()
                    if key.lower() not in {"host", "connection", "content-length"}
                }
                if self.command == "PATCH":
                    owner.commands.append(
                        {
                            "path": path,
                            "body": data,
                            "key": self.headers.get("Idempotency-Key"),
                            "etag": self.headers.get("If-Match"),
                        }
                    )
                if self.command == "GET" and not path.endswith("/meta"):
                    time.sleep(owner.delay)
                    if owner.fail_reads:
                        self.send_response(503)
                        body = (
                            b'{"code":"test_offline","message":"Injected outage","retryable":true}'
                        )
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                try:
                    with owner.client.stream(
                        self.command, owner.upstream + path, content=data, headers=headers
                    ) as response:
                        if self.command == "PATCH" and owner.drop_next_patch:
                            response.read()
                            owner.drop_next_patch = False
                            self.close_connection = True
                            self.connection.shutdown(socket.SHUT_RDWR)
                            return
                        meta = path.endswith("/meta") and owner.wrong_service
                        body = None
                        if self.command == "GET" and path == "/config" and owner.stale_config:
                            body = json.dumps(owner.stale_config).encode()
                        if meta:
                            body = json.loads(response.read())
                            body["service"] = "hangar"
                            body = json.dumps(body).encode()
                        self.send_response(response.status_code)
                        for key, value in response.headers.items():
                            if key.lower() not in {
                                "transfer-encoding",
                                "connection",
                                "content-encoding",
                                "content-length",
                            }:
                                self.send_header(key, value)
                        length = (
                            len(body)
                            if body is not None
                            else response.headers.get("Content-Length")
                        )
                        if length is not None:
                            self.send_header("Content-Length", str(length))
                        else:
                            self.send_header("Connection", "close")
                            self.close_connection = True
                        self.end_headers()
                        if body is not None:
                            self.wfile.write(body)
                        else:
                            first = True
                            for chunk in response.iter_bytes(4096):
                                if path.split("?")[0].endswith("/content"):
                                    time.sleep(owner.chunk_delay)
                                    if first and owner.corrupt_content and chunk:
                                        chunk = bytes([chunk[0] ^ 1]) + chunk[1:]
                                    first = False
                                self.wfile.write(chunk)
                                self.wfile.flush()
                except BrokenPipeError, ConnectionResetError, ssl.SSLError:
                    self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.directory / "certificate.pem", self.directory / "key.pem")
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.base = f"https://127.0.0.1:{self.server.server_port}/proxy"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
        self.client.close()
