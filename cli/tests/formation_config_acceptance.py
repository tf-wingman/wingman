# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Installed Formation Config handles conflicts and uncertain outcomes over HTTPS."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from formation_fixture import CERTIFICATES, ROOT, FormationFixture
from formation_report_acceptance import navigate
from terminal_driver import Terminal


def edit(terminal, value):
    terminal.send("e")
    terminal.wait("Concurrent turns")
    terminal.send(f"\x15{value}\t\r")
    terminal.wait(f"Draft: {value} turns")


def review(terminal, revision):
    terminal.send("v")
    terminal.wait("Review Config change")
    terminal.wait(f"Expected revision: {revision}")
    terminal.wait("Changed key: dispatch_concurrency")


def writes(server):
    return [row for row in server.records() if row["method"] == "PATCH"]


def identical_retry(server):
    first, second = writes(server)[-2:]
    for key in ["key", "etag", "request_body", "path"]:
        assert first[key] == second[key], (first, second)


def applied(terminal, revision):
    terminal.wait(f"Config applied and read back · revision {revision}")
    terminal.wait("[e Edit]")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--report-directory", type=Path, required=True)
    args = parser.parse_args()
    root = args.report_directory
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["node", "tests/prepare.mjs"], cwd=ROOT / "frontend", check=True)
    with FormationFixture(root / "fixture") as server, tempfile.TemporaryDirectory() as temporary:
        arguments = ["--url", server.base, "--ca-file", str(CERTIFICATES / "ca.pem"),
                     "--config", str(Path(temporary) / "profile.toml")]
        terminal = Terminal(args.binary.resolve(), arguments, columns=160, rows=48)
        try:
            terminal.wait("69 Tasks")
            navigate(terminal, "Config")
            terminal.wait("Formation Config")
            terminal.wait("Effective: 8 turns")
            terminal.wait("Configured · read-only")
            edit(terminal, 12)
            review(terminal, 1)
            terminal.wait("Effective before change: 8")
            server.control(conflict=True)
            terminal.send("a")
            terminal.wait("Revision 2")
            terminal.wait("Draft retained")
            terminal.wait("Effective: 10 turns")
            terminal.wait("Draft: 12 turns")
            before = len(writes(server))
            terminal.send("a")
            terminal.wait("Review the current target")
            assert len(writes(server)) == before
            review(terminal, 2)
            terminal.send("a")
            applied(terminal, 3)
            edit(terminal, 14)
            review(terminal, 3)
            server.control(lost=True)
            terminal.send("a")
            terminal.wait("Outcome uncertain")
            terminal.send("q")
            terminal.wait("Resolve the original Config command")
            terminal.send("a")
            applied(terminal, 4)
            identical_retry(server)
            edit(terminal, 16)
            review(terminal, 4)
            server.control(pending_once=True)
            terminal.send("a")
            terminal.wait("Command recorded")
            terminal.send("a")
            applied(terminal, 5)
            identical_retry(server)
            edit(terminal, 18)
            review(terminal, 5)
            server.control(stale_read=True)
            terminal.send("a")
            terminal.wait("Revision 6 was accepted")
            terminal.send("q")
            terminal.wait("Resolve the original Config command")
            server.control(stale_read=False)
            terminal.send("r")
            applied(terminal, 6)
            terminal.wait("Effective: 18 turns")
            server.control(wrong_read=True)
            terminal.send("r")
            terminal.wait("different service or deployment")
            terminal.wait("Effective: 18 turns")
            server.control(wrong_read=False, missing_tag=True)
            terminal.send("r")
            terminal.wait_gone("different service or deployment")
            edit(terminal, 20)
            before = len(writes(server))
            terminal.send("v")
            terminal.wait("configuration has no revision tag")
            assert len(writes(server)) == before
            server.control(missing_tag=False)
            terminal.send("r")
            terminal.wait_gone("configuration has no revision tag")
            review(terminal, 6)
            terminal.click("[Back]")
            terminal.click("[Discard]")
            terminal.wait_gone("Draft:")
            edit(terminal, 22)
            terminal.send("q")
            terminal.wait("Return to Config or discard")
            terminal.send("\x1b")
            terminal.wait("Draft: 22 turns")
            navigate(terminal, "Projects")
            terminal.wait("Return to Config or discard")
            terminal.send("\r")
            terminal.wait("Ledger audit")
            navigate(terminal, "Config")
            terminal.wait("Effective: 18 turns")
            terminal.send("e")
            terminal.wait("Concurrent turns")
            terminal.send("\x15" + "24")
            terminal.send("\x1b")
            terminal.wait("Return to Config or discard")
            terminal.send("\x1b")
            terminal.wait("Concurrent turns")
            assert "24" in terminal.text
            terminal.send("\x03")
            terminal.wait("Return to Config or discard")
            terminal.send("\x03")
            terminal.wait("Return to Config or discard")
            terminal.send("\x1b")
            terminal.wait("Concurrent turns")
            terminal.send("\x1b")
            terminal.wait("Return to Config or discard")
            terminal.send("\r")
            terminal.wait("Effective: 18 turns")
            terminal.resize(80, 24)
            terminal.wait("Formation Config")
            server.control(read_failure=True)
            terminal.send("r")
            terminal.wait("Config readback temporarily unavailable")
            terminal.resize(80, 20)
            terminal.wait("[e Edit]")
            terminal.send("\x1b[F")
            terminal.wait("Configured · read-only")
            (root / "narrow-config.txt").write_text(terminal.text)
            terminal.quit()
        finally:
            terminal.close()
        assert len(writes(server)) == 7, writes(server)
        assert all(row["method"] == "GET" or row["path"].endswith("/config")
                   for row in server.records())
        assert all(row["request_body"]["changes"].keys() == {"dispatch_concurrency"}
                   for row in writes(server))
        (root / "qualification.json").write_text(json.dumps({
            "scope": "Installed binary in a real PTY; browser Config handlers over HTTPS",
            "conflict_retains_draft_and_requires_new_review": True,
            "lost_and_pending_results_retry_identically": True,
            "matching_revision_value_and_target_required_for_readback": True,
            "missing_precondition_cannot_write": True,
            "dirty_departure_cancel_and_discard": True,
            "unsubmitted_field_is_preserved_on_cancel": True,
            "read_only_secret_indicator": True,
            "only_explicit_config_writes": True,
            "terminal_restored": True,
        }, indent=2))
    print(f"Formation Config acceptance: {root}")


if __name__ == "__main__":
    main()
