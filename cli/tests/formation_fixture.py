"""Expose the browser's Formation response handlers to installed terminal clients."""

import json
import select
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CERTIFICATES = Path("/srv/build/wingman-implementation/web")


class FormationFixture:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.requests = root / "requests.jsonl"
        self.requests.write_text("")
        self.log = (root / "server.log").open("w")
        self.process = subprocess.Popen(
            [
                "node",
                str(ROOT / "frontend/tests/formation_fixture_server.mjs"),
                "--certificate",
                str(CERTIFICATES / "certificate.pem"),
                "--key",
                str(CERTIFICATES / "key.pem"),
                "--requests",
                str(self.requests),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
            bufsize=1,
        )
        ready = self.line()
        self.base, self.statuses = ready["base"], ready["statuses"]

    def line(self):
        if not select.select([self.process.stdout], [], [], 10)[0]:
            raise AssertionError(f"Fixture did not respond; inspect {self.root / 'server.log'}")
        line = self.process.stdout.readline()
        if not line:
            raise AssertionError(f"Fixture exited; inspect {self.root / 'server.log'}")
        result = json.loads(line)
        if "error" in result:
            raise AssertionError(result["error"])
        return result

    def control(self, **values):
        self.process.stdin.write(json.dumps(values) + "\n")
        self.process.stdin.flush()
        assert self.line()["controlled"]

    def records(self):
        if not self.requests.exists():
            return []
        return [json.loads(line) for line in self.requests.read_text().splitlines()]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log.close()
