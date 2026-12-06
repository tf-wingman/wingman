# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Both catalog field schemas and command recovery in keyboard/mouse PTYs."""

import argparse
import copy
import json
import subprocess
import tempfile
import time
from pathlib import Path

from hangar_read_acceptance import FIXTURE, ROOT, FixtureServer, click, mouse_quit
from terminal_driver import Terminal


def wait_absent(terminal, text):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        terminal.pump()
        if text not in terminal.text:
            return
    raise AssertionError(f"Still visible: {text!r}\n{terminal.text}")


class CatalogServer(FixtureServer):
    def __init__(self, certificates):
        super().__init__(certificates)
        self.cache = {}
        self.sequence = 500
        self.lose_add = False

    def catalog_page(self, path, query):
        page = copy.deepcopy(self.catalogs[path])
        page["items"] = [item for item in page["items"] if not item.get("retired_at")]
        if path == "templates":
            if query.get("cursor"):
                second = copy.deepcopy(page["items"][0])
                second.update(
                    id="019b2a9e-c600-7000-8000-000000000209", name="Frontend Developer"
                )
                page["items"] = [second]
            else:
                page["next_cursor"] = "templates-next"
        return page

    def command(self, method, path, body, headers):
        assert body["actor"] == {"kind": "commander"}
        key = headers["idempotency-key"]
        signature = method, path, body, headers.get("if-match")
        if key in self.cache:
            before, status, result = self.cache[key]
            assert before == signature
            return status, result
        parts = path.split("/")
        collection = parts[0]
        assert collection in ["groups", "harnesses"]
        record = next(
            (
                record
                for record in self.catalogs[collection]["items"]
                if len(parts) > 1 and record["id"] == parts[1]
            ),
            None,
        )
        fields = body.get("changes", body.get("overrides", body.get("definition")))
        if fields is not None:
            expected = {"name", "description", "compatible_template_ids"} | (
                {"base_group"}
                if collection == "groups"
                else {"connector", "instructions", "default_model", "default_effort"}
            )
            if method == "PATCH":
                assert set(fields) and set(fields) <= expected
            else:
                assert set(fields) == expected
                assert fields["compatible_template_ids"]
            if (
                collection == "harnesses"
                and fields.get("default_model") == "not-supported"
            ):
                return 422, {
                    "code": "unsupported_model",
                    "message": "Unsupported model",
                    "fields": [
                        {"path": "default_model", "reason": "Choose an installed model"}
                    ],
                }
        if method in ["PATCH", "DELETE"]:
            assert record is not None
            if record["origin"] == "built_in":
                return 409, {
                    "code": "protected_definition",
                    "message": "Built-in definition is protected",
                }
            if headers["if-match"] != f'"definition-{record["revision"]}"':
                return 412, {
                    "code": "revision_conflict",
                    "message": "Definition changed",
                    "current_revision": record["revision"],
                }
        if method == "DELETE":
            if record["live_usage"]:
                return 409, {
                    "code": "live_references",
                    "message": "Live instances still reference this definition",
                    "blockers": [
                        {
                            "kind": "live_instance",
                            "id": "active-worker",
                            "label": "Active task worker",
                        }
                    ],
                }
            record["retired_at"] = "2026-12-07T04:00:00Z"
            record["revision"] += 1
            result = {key: record[key] for key in ["id", "retired_at", "revision"]}
            status = 200
        elif method == "PATCH":
            record.update(fields)
            record["revision"] += 1
            result, status = copy.deepcopy(record), 200
        else:
            self.sequence += 1
            source = record or self.catalogs[collection]["items"][0]
            if record:
                assert body["source_revision"] == record["revision"]
            result = (
                copy.deepcopy(source)
                | fields
                | {
                    "id": f"019b2a9e-c600-7000-8000-{self.sequence:012}",
                    "origin": "custom",
                    "revision": 1,
                    "live_usage": 0,
                    "retired_at": None,
                    "source_id": record["id"] if record else None,
                    "source_revision": record["revision"] if record else None,
                }
            )
            self.catalogs[collection]["items"].append(copy.deepcopy(result))
            status = 201
            if self.lose_add and len(parts) == 1:
                self.lose_add = False
                self.drop_response = True
        self.cache[key] = signature, status, copy.deepcopy(result)
        return status, result


class Journey:
    def __init__(self, terminal, keyboard, collection):
        self.terminal, self.keyboard, self.collection = terminal, keyboard, collection
        self.count = 4 if collection == "groups" else 7

    def activate(self, label, tabs):
        if self.keyboard:
            self.terminal.send("\t" * tabs + "\r")
        else:
            click(self.terminal, label)

    def field(self, label, index):
        self.activate(label, index + 1)

    def name(self, value):
        self.field("Name", 0)
        self.terminal.wait("[Keep value]")
        self.terminal.send("\x15" + value)
        self.activate("[Keep value]", 1)
        wait_absent(self.terminal, "[Keep value]")

    def text(self, label, index, value):
        self.field(label, index)
        self.terminal.wait("Enter new line")
        self.terminal.send("\x15\x1b[200~" + value + "\x1b[201~")
        if self.keyboard:
            self.terminal.send("\x13")
        else:
            click(self.terminal, "[Keep value]")

    def choice(self, label, index, value, offset=0):
        self.field(label, index)
        self.terminal.wait(value)
        if self.keyboard:
            self.terminal.send("\x1b[B" * offset + "\r")
        else:
            click(self.terminal, value)

    def custom(self, label, index, value):
        self.field(label, index)
        self.activate("[Enter value]", 3)
        self.terminal.wait("[Keep value]")
        self.terminal.send("\x15" + value)
        self.activate("[Keep value]", 1)
        wait_absent(self.terminal, "[Keep value]")

    def review(self):
        self.activate("[Review changes]", self.count + 3)
        self.terminal.wait("Review · j/k scroll")

    def save(self):
        self.activate("[Save definition]", 3)

    def refresh(self):
        if self.keyboard:
            self.terminal.send("r")
        else:
            click(self.terminal, "[r Refresh]")

    def back(self):
        if self.keyboard:
            self.terminal.send("\x1b")
        else:
            click(self.terminal, "[Back to fields]")

    def templates(self):
        self.field("Compatible templates", self.count - 1)
        self.terminal.wait("Backend Developer")
        if self.keyboard:
            self.terminal.send("\r")
        else:
            click(self.terminal, "Backend Developer")
        self.activate("[More templates]", 3)
        self.terminal.wait("Frontend Developer")
        if self.keyboard:
            self.terminal.send("\r")
        else:
            click(self.terminal, "Frontend Developer")
        self.terminal.wait("2 selected")
        self.back()


def journey(binary, certificates, temporary, collection, keyboard):
    with CatalogServer(certificates) as server:
        terminal = Terminal(
            binary,
            [
                "--url",
                server.base,
                "--ca-file",
                str(certificates / "ca.pem"),
                "--config",
                str(temporary / f"{collection}-{keyboard}.toml"),
            ]
            + (["--no-mouse"] if keyboard else []),
        )
        controls = Journey(terminal, keyboard, collection)
        builtin = copy.deepcopy(server.catalogs[collection]["items"][0])
        try:
            terminal.wait("owner@endurance")
            if keyboard:
                terminal.send(
                    "m" + "\x1b[B" * (2 if collection == "groups" else 3) + "\r"
                )
                terminal.wait(builtin["name"])
                terminal.send("\r")
            else:
                click(terminal, "[Menu]")
                click(terminal, collection.title())
                click(terminal, builtin["name"])
            terminal.wait("Origin: built_in")
            if keyboard:
                terminal.send("e")
                terminal.wait("Built-in and retired definitions")
                assert not server.writes
                terminal.send("c")
            else:
                assert "[e Edit]" not in terminal.text
                assert "[d Remove]" not in terminal.text
                click(terminal, "[c Clone]")
            terminal.wait("[Review changes]")
            if keyboard:
                terminal.send("\x1b[F\r")
                terminal.wait("Backend Developer")
                terminal.wait("[Back to fields]")
                terminal.send("\x1b")
                terminal.wait("[Review changes]")
                terminal.send("\x1b[H\r")
                terminal.wait("[Keep value]")
                terminal.send("\x1b")
                wait_absent(terminal, "[Keep value]")
            controls.name("CLI clone")
            controls.review()
            controls.save()
            terminal.wait("Saved custom definition CLI clone")
            cloned = server.catalogs[collection]["items"][-1]
            assert cloned["source_id"] == builtin["id"]
            if collection == "harnesses":
                assert cloned["instructions"] == builtin["instructions"]
            if keyboard:
                terminal.send("e")
            else:
                click(terminal, "[e Edit]")
            terminal.wait("[Review changes]")
            controls.name("CLI revised")
            if collection == "harnesses":
                controls.text(
                    "Instructions",
                    3,
                    "First revised line\n\tUnicode 界 é\n\nLast revised line\n",
                )
            controls.review()
            cloned["description"] = "Concurrent server description"
            cloned["revision"] = 2
            controls.save()
            terminal.wait("Definition changed")
            controls.refresh()
            terminal.wait("revision 2")
            if keyboard:
                terminal.send("jjj")
            else:
                terminal.send("\x1b[<65;5;12M")
            terminal.wait("CLI revised")
            controls.save()
            terminal.wait("Saved custom definition CLI revised")
            assert cloned["name"] == "CLI revised" and cloned["revision"] == 3
            assert cloned["description"] == "Concurrent server description"
            if collection == "harnesses":
                assert (
                    cloned["instructions"]
                    == "First revised line\n\tUnicode 界 é\n\nLast revised line\n"
                )
            if keyboard:
                terminal.send("d")
            else:
                click(terminal, "[d Remove]")
            terminal.wait("[Remove definition]")
            cloned["live_usage"] = 1
            controls.activate("[Remove definition]", 3)
            terminal.wait("Live instances still reference")
            controls.refresh()
            terminal.wait("1 live")
            assert "[Remove definition]" not in terminal.text
            cloned["live_usage"] = 0
            controls.refresh()
            terminal.wait("[Remove definition]")
            controls.activate("[Remove definition]", 3)
            terminal.wait("Custom definition retired")
            assert cloned["retired_at"]
            if keyboard:
                terminal.send("a")
            else:
                click(terminal, "[a Add definition]")
            terminal.wait("New custom definition")
            controls.name("CLI independent")
            controls.text(
                "Description", 1, "Description line one\nDescription line two"
            )
            if collection == "groups":
                controls.choice("Base responsibility", 2, "drone", 3)
            else:
                controls.choice("Coding tool connector", 2, "opencode")
                controls.text(
                    "Instructions", 3, "New instructions\n\tKeep whitespace.\n"
                )
                controls.choice("Default model", 4, "openai/gpt-6.1-sol")
                controls.choice("Reasoning effort", 5, "medium", 1)
            controls.templates()
            if collection == "harnesses":
                controls.custom("Default model", 4, "not-supported")
                controls.review()
                controls.save()
                terminal.wait("Unsupported model")
                controls.back()
                controls.choice("Default model", 4, "openai/gpt-6.1-sol")
            controls.review()
            server.lose_add = keyboard and collection == "harnesses"
            controls.save()
            if keyboard and collection == "harnesses":
                terminal.wait("[Retry same command]")
                terminal.send("\x1b")
                terminal.wait("Resolve the original catalog command")
                terminal.send("r")
            terminal.wait("Saved custom definition CLI independent")
            created = server.catalogs[collection]["items"][-1]
            assert created["source_id"] is None
            assert len(created["compatible_template_ids"]) == 2
            assert (
                created["description"] == "Description line one\nDescription line two"
            )
            assert server.catalogs[collection]["items"][0] == builtin
            assert server.instances == FIXTURE["instances"]
            if keyboard:
                terminal.send("e")
            else:
                click(terminal, "[e Edit]")
            terminal.wait("[Review changes]")
            controls.name("DO NOT SAVE THIS DRAFT")
            if keyboard:
                terminal.send("\x1b")
            else:
                click(terminal, "[Cancel]")
            terminal.wait("Discard catalog changes?")
            if keyboard:
                terminal.send("\x1b")
            else:
                click(terminal, "[Cancel]")
            wait_absent(terminal, "Discard catalog changes?")
            terminal.wait("DO NOT SAVE THIS DRAFT")
            if keyboard:
                terminal.send("\x1b")
            else:
                click(terminal, "[Cancel]")
            terminal.wait("Discard catalog changes?")
            if keyboard:
                terminal.send("\r")
            else:
                click(terminal, "[Discard draft]")
            terminal.wait("[e Edit]")
            assert created["name"] == "CLI independent"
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
        for collection in ["groups", "harnesses"]:
            for keyboard in [True, False]:
                journey(
                    arguments.binary.resolve(),
                    Path("/srv/build/wingman-implementation/web"),
                    Path(temporary),
                    collection,
                    keyboard,
                )
    arguments.report.parent.mkdir(parents=True, exist_ok=True)
    arguments.report.write_text(
        json.dumps(
            {
                "scope": "HTTPS fixtures shared with web and real PTY; no native agent execution",
                "both_catalog_schemas_keyboard_and_mouse": True,
                "add_clone_edit_remove": True,
                "multiline_and_template_selection_preserved": True,
                "revision_conflict_retains_draft": True,
                "live_reference_and_builtin_protection": True,
                "lost_create_response_reconciled": True,
                "bound_instance_revisions_unchanged": True,
                "unsupported_model_recovery": True,
                "dirty_departure_review": True,
            },
            indent=2,
        )
    )
    print(f"Hangar catalog acceptance: {arguments.report}")


if __name__ == "__main__":
    main()
