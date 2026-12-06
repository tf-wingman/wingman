# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Targeted Config editing, recovery, readback and dirty connection departure."""

import argparse
import copy
import json
import subprocess
import tempfile
from pathlib import Path

from hangar_catalog_acceptance import wait_absent
from hangar_read_acceptance import (
    FIXTURE,
    ROOT,
    FixtureServer,
    click,
    mouse_quit,
    wait_wrapped,
)
from terminal_driver import Terminal

MAIN = FIXTURE["nodes"]["items"][0]["id"]
SECONDARY = FIXTURE["nodes"]["items"][1]["id"]


class ConfigServer(FixtureServer):
    def __init__(self, certificates):
        super().__init__(certificates)
        self.configs = {
            body["target"]["id"]: copy.deepcopy(body) for body in FIXTURE["configs"]
        }
        self.cache = {}
        self.conflict = False
        self.lost = False
        self.pending = False
        self.wrong_ack = False
        self.wrong_read = False
        self.stale_read = None
        self.hold_old_read = False
        self.restart = False
        self.applied = 0
        for body in self.configs.values():
            body["settings"].extend(
                [
                    {
                        "key": "private_credential",
                        "label": "Private credential",
                        "type": "secret",
                        "configured": True,
                        "effective": "__SECRET_MUST_NOT_RENDER__",
                        "pending": None,
                        "mutable": False,
                        "restart_required": False,
                    },
                    {
                        "key": "audit_enabled",
                        "label": "Audit enabled",
                        "type": "boolean",
                        "effective": True,
                        "pending": None,
                        "mutable": True,
                        "restart_required": False,
                    },
                    {
                        "key": "display_mode",
                        "label": "Display mode",
                        "type": "string",
                        "choices": ["compact", "full"],
                        "effective": "compact",
                        "pending": None,
                        "mutable": True,
                        "restart_required": False,
                    },
                ]
            )

    def read(self, path, query):
        if path != "config":
            return None
        target = query.get("node_id", [MAIN])[0]
        if target not in self.configs:
            return (
                503,
                {
                    "code": "node_unreachable",
                    "message": "The selected node is unreachable",
                },
                '"unavailable"',
            )
        if self.stale_read is not None:
            body, self.stale_read = self.stale_read, None
        else:
            body = copy.deepcopy(self.configs[target])
        if self.wrong_read:
            self.wrong_read = False
            body["target"]["id"] = MAIN if target == SECONDARY else SECONDARY
        return 200, body, f'"config-{target}-{body["revision"]}"'

    def command(self, method, path, body, headers):
        assert method == "PATCH" and path == "config"
        assert body["actor"] == {"kind": "commander"}
        assert "authorization" not in headers
        key = headers["idempotency-key"]
        signature = method, path, body, headers["if-match"]
        if key in self.cache:
            before, result = self.cache[key]
            assert before == signature
            return 200, copy.deepcopy(result)
        target = body["target"]["id"]
        value = self.configs[target]
        if self.conflict:
            self.conflict = False
            value["revision"] += 1
            value["settings"][0]["effective"] = 11
            return 412, {
                "code": "config_changed",
                "message": "Config changed since it was read",
                "current_revision": value["revision"],
            }
        assert headers["if-match"] == f'"config-{target}-{value["revision"]}"'
        assert value["target"] == body["target"]
        before = copy.deepcopy(value)
        value["revision"] += 1
        self.applied += 1
        results = []
        for field, change in body["changes"].items():
            setting = next(
                setting for setting in value["settings"] if setting["key"] == field
            )
            assert setting["mutable"] and setting["type"] != "secret"
            if self.restart:
                setting["pending"] = change
                setting["restart_required"] = True
            else:
                setting["effective"] = change
            results.append(
                {
                    "key": field,
                    "state": "pending_restart" if self.restart else "applied",
                    "effective": setting["effective"],
                    "pending": setting["pending"],
                }
            )
        self.restart = False
        result = {
            "target": body["target"],
            "revision": value["revision"],
            "results": results,
            "observed_at": value["observed_at"],
        }
        self.cache[key] = signature, copy.deepcopy(result)
        if self.hold_old_read:
            self.hold_old_read = False
            self.stale_read = before
        if self.lost:
            self.lost = False
            self.drop_response = True
        if self.pending:
            self.pending = False
            return 202, {
                "state": "pending",
                "target": body["target"],
                "revision": value["revision"],
                "operation_id": "pending-config",
            }
        if self.wrong_ack:
            self.wrong_ack = False
            result["target"] = {"service": "hangar", "id": MAIN}
        return 200, result


class Journey:
    def __init__(self, terminal, keyboard):
        self.terminal, self.keyboard = terminal, keyboard

    def key_or_click(self, key, label):
        if self.keyboard:
            self.terminal.send(key)
        else:
            click(self.terminal, label)

    def heartbeat(self, value):
        if self.keyboard:
            self.terminal.send("\x1b[He")
        else:
            click(self.terminal, "Heartbeat interval")
        self.terminal.wait("[Keep value]")
        self.terminal.send("\x15" + str(value))
        self.key_or_click("\t\r", "[Keep value]")
        wait_absent(self.terminal, "[Keep value]")

    def review(self):
        self.key_or_click("v", "[v Review]")
        self.terminal.wait("Review target and changed keys")

    def apply(self):
        self.key_or_click("a", "[a Apply]")

    def refresh(self):
        self.key_or_click("r", "[r Refresh]")

    def retry(self):
        self.key_or_click("r", "[Retry same command]")


def journey(binary, certificates, temporary, keyboard):
    with ConfigServer(certificates) as server:
        terminal = Terminal(
            binary,
            [
                "--url",
                server.base,
                "--ca-file",
                str(certificates / "ca.pem"),
                "--config",
                str(temporary / f"config-{keyboard}.toml"),
            ]
            + (["--no-mouse"] if keyboard else []),
        )
        controls = Journey(terminal, keyboard)
        try:
            terminal.wait("owner@endurance")
            if keyboard:
                terminal.send("m" + "\x1b[B" * 5 + "\r")
            else:
                click(terminal, "[Menu]")
                click(terminal, "Config")
            terminal.wait("Config · owner@atlantis")
            terminal.wait("Heartbeat interval")
            terminal.wait("Configured")
            assert "__SECRET_MUST_NOT_RENDER__" not in terminal.output
            controls.key_or_click("g", "[g Drift]")
            terminal.wait("Commander handle observations")
            if keyboard:
                terminal.send("\x1b[F")
            else:
                terminal.send("\x1b[<65;5;14M")
            terminal.wait("Unknown: offline")
            controls.key_or_click("\x1b", "[Back]")
            terminal.wait("[t Target node]")
            controls.key_or_click("t", "[t Target node]")
            terminal.wait("owner@endeavour")
            if keyboard:
                terminal.send("\x1b[B\r")
            else:
                click(terminal, "owner@endeavour")
            terminal.wait("Config · owner@endeavour")
            terminal.wait("Heartbeat interval")
            controls.key_or_click("e", "Heartbeat interval")
            terminal.wait("[Keep value]")
            terminal.send("\x15999")
            controls.key_or_click("\t\r", "[Keep value]")
            terminal.wait("permitted range")
            assert not server.writes
            if keyboard:
                terminal.send("\x1b[Z")
            else:
                click(terminal, "999")
            terminal.send("\x1513")
            controls.key_or_click("\t\r", "[Keep value]")
            wait_absent(terminal, "[Keep value]")
            controls.review()
            terminal.wait(SECONDARY)
            server.conflict = True
            controls.apply()
            terminal.wait("Config changed since it was read")
            terminal.wait("Revision: 2")
            terminal.wait("Draft: 13")
            server.hold_old_read = True
            controls.apply()
            wait_wrapped(terminal, "readback still reports revision 2")
            assert len(server.writes) == 2
            if keyboard:
                terminal.send("t")
                terminal.wait("Refresh Config readback")
            controls.key_or_click("r", "[r Refresh readback]")
            terminal.wait("Config applied and read back")
            terminal.wait("Effective: 13")
            assert len(server.writes) == 2
            assert server.configs[MAIN]["settings"][0]["effective"] == 10

            # Object values use a multiline field and stay typed in the command.
            if keyboard:
                terminal.send("\x1b[H\x1b[B\r")
            else:
                click(terminal, "Commander chat handles")
            terminal.wait("JSON object")
            terminal.send("\x15[]")
            controls.key_or_click("\x13", "[Keep value]")
            terminal.wait("Enter a JSON object")
            terminal.send(
                '\x15\x1b[200~{"telegram":"commander","discord":"same-user"}\x1b[201~'
            )
            controls.key_or_click("\x13", "[Keep value]")
            terminal.wait("[v Review]")
            controls.review()
            server.lost = True
            controls.apply()
            terminal.wait("[Retry same command]")
            controls.retry()
            terminal.wait("Config applied and read back")
            assert server.configs[SECONDARY]["settings"][1]["effective"] == {
                "telegram": "commander",
                "discord": "same-user",
            }
            assert server.writes[-1][2:] == server.writes[-2][2:]
            if keyboard:
                terminal.send("\x1b[H" + "\x1b[B" * 3 + "\r")
            else:
                click(terminal, "Audit enabled")
            terminal.wait("Choose audit_enabled")
            controls.key_or_click("\x1b[B\r", "false")
            terminal.wait("[v Review]")
            if keyboard:
                terminal.send("\x1b[B\r")
            else:
                click(terminal, "Display mode")
            terminal.wait("Choose display_mode")
            controls.key_or_click("\x1b[B\r", "full")
            terminal.wait("[v Review]")
            controls.review()
            controls.apply()
            terminal.wait("Config applied and read back")
            assert server.writes[-1][2]["changes"] == {
                "audit_enabled": False,
                "display_mode": "full",
            }

            if keyboard:
                # An incompatible acknowledgement cannot release the original command.
                controls.heartbeat(14)
                controls.review()
                server.wrong_ack = True
                controls.apply()
                terminal.wait("Incompatible Config acknowledgement")
                controls.retry()
                terminal.wait("Config applied and read back")
                controls.heartbeat(15)
                controls.review()
                server.pending = True
                controls.apply()
                terminal.wait("Operation recorded;")
                controls.retry()
                terminal.wait("Config applied and read back")
                controls.heartbeat(16)
                server.wrong_read = True
                controls.refresh()
                terminal.wait("different node")
                terminal.wait("Draft: 16")
                controls.refresh()
                terminal.wait("Effective: 15")
            else:
                controls.heartbeat(16)

            # A dirty target cannot be silently abandoned when choosing Connection.
            controls.key_or_click("m", "[Menu]")
            if keyboard:
                terminal.send("\x1b[B\x1b[B\r")
            else:
                click(terminal, "Connection")
            terminal.wait("Apply on Config or discard")
            controls.key_or_click("\x1b", "[Cancel]")
            terminal.wait("Draft: 16")
            wait_absent(terminal, "Apply on Config or discard")
            controls.key_or_click("m", "[Menu]")
            if keyboard:
                terminal.send("\x1b[B\x1b[B\r")
            else:
                click(terminal, "Connection")
            terminal.wait("Apply on Config or discard")
            controls.key_or_click("\r", "[Discard draft]")
            terminal.wait("[e Edit connection]")
            controls.key_or_click("e", "[e Edit connection]")
            terminal.wait("Local profile")
            if keyboard:
                terminal.send("\t\t\x15alternate-profile" + "\t" * 4 + "\r")
            else:
                # Typing into a field is allowed in the mouse-only journey.
                from hangar_membership_acceptance import fill

                fill(terminal, "Local profile", "alternate-profile")
                click(terminal, "[Connect]")
            terminal.wait("owner@endurance")
            if keyboard:
                terminal.send("m" + "\x1b[B" * 5 + "\r")
            else:
                click(terminal, "[Menu]")
                click(terminal, "Config")
            terminal.wait("Config · owner@atlantis")
            terminal.wait("Effective: 10")
            assert "Draft: 16" not in terminal.text
            controls.key_or_click("t", "[t Target node]")
            terminal.wait("owner@endurance")
            if keyboard:
                terminal.send("\x1b[H\x1b[B\x1b[B\r")
            else:
                click(terminal, "owner@endurance")
            terminal.wait("The selected node is unreachable")
            terminal.wait("Config · owner@endurance")
            assert "Effective: 10" not in terminal.text
            controls.key_or_click("t", "[t Target node]")
            terminal.wait("owner@atlantis")
            controls.key_or_click("\x1b[H\r", "owner@atlantis")
            terminal.wait("Effective: 10")
            assert "__SECRET_MUST_NOT_RENDER__" not in terminal.output
            if keyboard:
                terminal.quit()
            else:
                mouse_quit(terminal)
            assert server.applied == (5 if keyboard else 3)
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
                "scope": "HTTPS fixture and real PTY, not live-node Config changes",
                "keyboard_and_mouse_targeted_config": True,
                "conflict_retains_draft": True,
                "readback_before_release": True,
                "typed_object_values": True,
                "boolean_and_enum_controls": True,
                "invalid_values_retain_the_editor": True,
                "offline_target_and_handle_drift": True,
                "secret_values_not_rendered": True,
                "lost_and_pending_write_replay": True,
                "mismatched_acknowledgement_and_read_guard": True,
                "dirty_profile_departure_review": True,
            },
            indent=2,
        )
    )
    print(f"Hangar Config acceptance: {arguments.report}")


if __name__ == "__main__":
    main()
