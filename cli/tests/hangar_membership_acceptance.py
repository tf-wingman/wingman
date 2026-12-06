# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Keyboard and mouse membership commands over HTTPS in a real terminal."""

import argparse
import copy
import json
import subprocess
import tempfile
import time
from pathlib import Path

from hangar_read_acceptance import ROOT, FixtureServer, click, coordinates, mouse_quit
from terminal_driver import Terminal

NODE_ID = "019b2a9e-c600-7000-8000-000000000555"
FINGERPRINT = "SHA256:FIXTURE_APPROVED_HOST_KEY"
VALUES = [
    "pilot",
    "new-host",
    "2222",
    "fleet-key",
    "https://new-host.test/hangar/api/v1",
]


class MembershipServer(FixtureServer):
    def __init__(self, certificates, keyboard):
        super().__init__(certificates)
        self.keyboard = keyboard
        self.fail_probe = keyboard
        self.timeout_add = keyboard
        self.cache = {}
        self.removals = 0
        self.nodes["items"][2]["blockers"] = [
            {
                "kind": "live_instance",
                "id": "active-worker",
                "label": "Active task worker",
            }
        ]

    def advance_revision(self):
        self.nodes["membership_revision"] += 1
        revision = self.nodes["membership_revision"]
        self.nodes["membership_etag"] = f'"membership-{revision}"'
        return revision

    def command(self, method, path, body, headers):
        assert body["actor"] == {"kind": "commander"}
        key = headers["idempotency-key"]
        signature = (method, path, body, headers.get("if-match"))
        if key in self.cache:
            original, status, result = self.cache[key]
            assert signature == original, (signature, original)
            if path.startswith("nodes/") and result.get("state") == "pending":
                self.removals += 1
                node = next(
                    node for node in self.nodes["items"] if node["id"] == NODE_ID
                )
                node["retired_at"] = "2026-12-06T04:00:00Z"
                revision = self.advance_revision()
                result = {
                    "node_id": NODE_ID,
                    "retired_at": node["retired_at"],
                    "retired_coordinator_id": node["coordinator"]["id"],
                    "membership_revision": revision,
                }
                self.cache[key] = signature, 200, result
                return 200, result
            return status, result
        if path == "node-probes":
            assert [
                str(body[field])
                for field in ("user", "host", "port", "identity_ref", "https_base")
            ] == VALUES
            if self.fail_probe:
                self.fail_probe = False
                return 409, {
                    "code": "ssh_key_changed",
                    "message": "The SSH host key has changed",
                }
            if "approved_fingerprint" not in body:
                result = {"state": "confirmation_required", "fingerprint": FINGERPRINT}
            else:
                assert body["approved_fingerprint"] == FINGERPRINT
                result = {
                    "state": "verified",
                    "fingerprint": FINGERPRINT,
                    "probe_id": "019b2a9e-c600-7000-8000-000000000556",
                    "expires_at": "2026-12-06T05:00:00Z",
                    "node_identity": {
                        "id": NODE_ID,
                        "user": "pilot",
                        "host": "new-host",
                        "role": "secondary",
                    },
                    "cluster_id": "fleet",
                    "api_major": 1,
                    "installed": True,
                    "https_reachable": True,
                }
            self.cache[key] = signature, 200, result
            return 200, result
        if headers["if-match"] != self.nodes["membership_etag"]:
            return 412, {
                "code": "revision_conflict",
                "message": "Membership changed",
                "current_revision": self.nodes["membership_revision"],
            }
        if method == "POST" and path == "nodes":
            assert body["probe_id"].endswith("556")
            node = copy.deepcopy(self.nodes["items"][1])
            node.update(
                {
                    "id": NODE_ID,
                    "ssh": {"user": "pilot", "host": "new-host", "port": 2222},
                    "https_base": VALUES[-1],
                    "instance_count": 1,
                    "coordinator": {
                        "id": "idle-coordinator",
                        "label": "Idle newcomer Coordinator",
                    },
                    "membership_revision": self.advance_revision(),
                }
            )
            self.nodes["items"].append(node)
            coordinator = copy.deepcopy(self.instances["items"][0])
            coordinator.update(
                {
                    "id": node["coordinator"]["id"],
                    "label": node["coordinator"]["label"],
                    "node": {"id": NODE_ID, "label": "pilot@new-host"},
                    "base_group": "coordinator",
                }
            )
            self.instances["items"].append(coordinator)
            self.cache[key] = signature, 201, node
            if self.timeout_add:
                self.timeout_add = False
                # Commit first, then exceed the client's real 30-second read
                # timeout. Its retry must reconcile this exact command.
                time.sleep(31)
            return 201, node
        if method == "DELETE" and path == f"nodes/{NODE_ID}":
            result = {"state": "pending", "operation_id": "removal", "node_id": NODE_ID}
            self.cache[key] = signature, 202, result
            return 202, result
        raise AssertionError((method, path, body))


def activate(terminal, tabs):
    terminal.send("\t" * tabs + "\r")


def fill(terminal, label, value):
    x, y = coordinates(terminal, label)
    y += 1
    terminal.send(f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m")
    terminal.send("\x15" + value)


def journey(binary, certificates, temporary, keyboard):
    with MembershipServer(certificates, keyboard) as server:
        terminal = Terminal(
            binary,
            [
                "--url",
                server.base,
                "--ca-file",
                str(certificates / "ca.pem"),
                "--config",
                str(temporary / f"{keyboard}.toml"),
            ]
            + (["--no-mouse"] if keyboard else []),
        )
        try:
            terminal.wait("owner@endurance")
            if keyboard:
                terminal.send("\r")
                terminal.wait("Role: main")
                terminal.send("d")
                terminal.wait("Main and retired nodes cannot be removed")
                assert not server.writes
                terminal.send("\x1b")
                terminal.send("\x1b[B\x1b[B\r")
                terminal.wait("Reachability: offline")
                terminal.send("d")
                terminal.wait("Blocking reference:")
                assert "[Remove membership]" not in terminal.text
                assert not server.writes
                terminal.send("\x1b\x1b")
                terminal.send("a")
                terminal.wait("SSH username")
                terminal.send(
                    "\t".join(VALUES[:2]) + "\t\x15" + "\t".join(VALUES[2:]) + "\t\r"
                )
                terminal.wait("The SSH host key has changed")
                activate(terminal, 3)  # Edit retained target.
                terminal.wait("Edit SSH target")
                terminal.wait("new-host")
                activate(terminal, 5)
                terminal.wait(FINGERPRINT)
                activate(terminal, 4)
                terminal.wait("Installed identity:")
                server.advance_revision()
                activate(terminal, 4)
                terminal.wait("Membership changed")
                terminal.send("r")
                # Wait until the fresh membership snapshot has been displayed.
                terminal.send("\x1b[F")
                terminal.wait("Membership revision: 2")
                activate(terminal, 4)
                terminal.wait("Retry same command", timeout=35)
                terminal.send("\x1b")
                terminal.wait("Resolve the original membership command")
                terminal.send("r")
            else:
                click(terminal, "[a Add node]")
                for label, value in zip(
                    [
                        "SSH username",
                        "SSH hostname",
                        "SSH port",
                        "SSH identity reference",
                        "Hangar HTTPS API base",
                    ],
                    VALUES,
                    strict=True,
                ):
                    fill(terminal, label, value)
                click(terminal, "[Verify installation]")
                terminal.wait(FINGERPRINT)
                click(terminal, "[Approve fingerprint]")
                terminal.wait("Installed identity:")
                click(terminal, "[Add node]")
            terminal.wait("pilot@new-host")
            if keyboard:
                terminal.send("\x1b[F\r")
                terminal.wait("SSH port: 2222")
                terminal.send("d")
            else:
                click(terminal, "pilot@new-host")
                click(terminal, "[d Remove node]")
            terminal.wait("Idle newcomer Coordinator")
            if keyboard:
                activate(terminal, 3)
            else:
                click(terminal, "[Remove membership]")
            terminal.wait("Operation recorded;")
            if keyboard:
                terminal.send("r")
            else:
                click(terminal, "[Retry same command]")
            terminal.wait("Membership updated")
            node = next(node for node in server.nodes["items"] if node["id"] == NODE_ID)
            assert node["retired_at"]
            assert server.removals == 1
            adds = [write for write in server.writes if write[:2] == ("POST", "nodes")]
            if keyboard:
                assert len(adds) == 3, adds
                assert adds[0][3]["idempotency-key"] != adds[1][3]["idempotency-key"]
                assert adds[1][2:] == adds[2][2:]
            else:
                assert len(adds) == 1
            assert len(server.nodes["items"]) == 5
            assert server.nodes["membership_revision"] == (4 if keyboard else 3)
            if keyboard:
                terminal.quit()
            else:
                mouse_quit(terminal)
        finally:
            terminal.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    arguments = parser.parse_args()
    subprocess.run(["node", "tests/prepare.mjs"], cwd=ROOT / "frontend", check=True)
    with tempfile.TemporaryDirectory() as temporary:
        for keyboard in [True, False]:
            journey(
                arguments.binary.resolve(),
                Path("/srv/build/wingman-implementation/web"),
                Path(temporary),
                keyboard,
            )
    arguments.report.parent.mkdir(parents=True, exist_ok=True)
    arguments.report.write_text(
        json.dumps(
            {
                "scope": "HTTPS fixture and real PTY; SSH checks are simulated by the server",
                "keyboard_and_mouse_membership": True,
                "main_and_live_reference_protection": True,
                "failed_probe_retains_target": True,
                "fingerprint_approval": True,
                "membership_conflict_refresh": True,
                "real_read_timeout_reuses_command": True,
                "pending_removal_reconciles": True,
                "idle_coordinator_named_in_confirmation": True,
            },
            indent=2,
        )
    )
    print(f"Hangar membership acceptance: {arguments.report}")


if __name__ == "__main__":
    main()
