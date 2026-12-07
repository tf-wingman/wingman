# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Installed Formation board and Project journeys in a real PTY over HTTPS."""

import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

from formation_fixture import CERTIFICATES, ROOT, FormationFixture
from terminal_driver import Terminal


def uuid(index):
    return f"019b2a9e-c600-7000-8000-{index:012}"


def filter_values(terminal, values):
    terminal.send("/")
    terminal.wait("Board filters")
    for value in values:
        terminal.send("\x15" + value + "\t")
    terminal.send("\r")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--report-directory", type=Path, required=True)
    args = parser.parse_args()
    root = args.report_directory
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["node", "tests/prepare.mjs"], cwd=ROOT / "frontend", check=True)
    with FormationFixture(root / "fixture") as server, tempfile.TemporaryDirectory() as temporary:
        arguments = [
            "--url",
            server.base,
            "--ca-file",
            str(CERTIFICATES / "ca.pem"),
            "--config",
            str(Path(temporary) / "profile.toml"),
        ]
        terminal = Terminal(args.binary.resolve(), arguments + ["--no-mouse"])
        try:
            terminal.wait("69 Tasks")
            captures = []
            for index, labels in enumerate(
                [
                    ["Created"],
                    ["In Progress"],
                    ["Submitted", "Testing"],
                    ["Findings Submitted", "Fixing", "Fix Submitted"],
                    ["Paused", "Stopped by User"],
                    ["Done", "Failed", "Blocked", "Cancelled"],
                ]
            ):
                if index:
                    terminal.send("\x1b[C")
                for label in labels:
                    if label == "Cancelled":
                        terminal.send("\x1b[B" * 3)
                    terminal.wait(label)
                captures.append(terminal.text)
            (root / "keyboard-lanes.txt").write_text("\n\n".join(captures))
            terminal.send("\x1b[D" * 5)
            terminal.wait("[Next page]")
            terminal.send("\x1b[6~")
            terminal.wait("Queued audit 037")
            terminal.send("\x1b[6~")
            terminal.wait("Queued audit 063")
            terminal.send("\x1b[5~")
            terminal.wait("Queued audit 037")
            terminal.send("r")
            deadline = time.monotonic() + 5
            while not any("cursor=selected" in row["path"] for row in server.records()):
                terminal.pump()
                assert time.monotonic() < deadline, "Refresh did not fetch the selected page"
            terminal.wait("Queued audit 037")
            terminal.send("\r")
            terminal.wait_wrapped("Task: " + uuid(137))
            terminal.send("\x1b")
            filter_values(terminal, [uuid(1), uuid(1030), "fixer", uuid(31), "", "", "", "", ""])
            terminal.wait("1 Tasks")
            terminal.send("\x1b[C" * 2)
            terminal.wait("testing · audit ledger")
            terminal.send("\r")
            terminal.wait_wrapped("Task: " + uuid(103))
            terminal.wait("Assignee:")
            terminal.resize(160, 48)
            terminal.wait_wrapped("Task: " + uuid(103))
            terminal.wait("Tester:")
            terminal.send("\x1b")
            terminal.wait("1 Tasks")
            terminal.quit()
        finally:
            terminal.close()

        terminal = Terminal(args.binary.resolve(), arguments, columns=160, rows=48)
        try:
            terminal.wait("69 Tasks")
            terminal.click("Closed")
            terminal.wait("done · audit ledger")
            terminal.click("done · audit ledger")
            terminal.wait_wrapped("Task: " + uuid(108))
            terminal.wait("Original payload")
            terminal.click("[All projects]")
            terminal.wait_gone("Original payload")
            terminal.wait("69 Tasks")
            terminal.click("[Menu]")
            terminal.click("Projects")
            terminal.wait("Ledger audit")
            terminal.click("Ledger audit")
            terminal.wait("Workspace:")
            terminal.wait("/workspace/ledger")
            terminal.click("[Project board]")
            terminal.wait("68 Tasks")
            terminal.click("Queue")
            terminal.click("[Next page]")
            terminal.wait("Queued audit 037")
            terminal.click("[All projects]")
            terminal.wait("69 Tasks")
            server.control(fail_board=True)
            terminal.click("[Refresh]")
            terminal.wait("Board temporarily unavailable")
            terminal.wait("69 Tasks")
            server.control(fail_board=False)
            terminal.click("[Refresh]")
            terminal.wait("69 Tasks")
            server.control(delay_ms=500)
            terminal.send("r?")
            terminal.wait("Keys", timeout=0.4)
            terminal.send("\x1b")
            terminal.send("m\x1b[B\r/")
            terminal.wait("Project search")
            terminal.send("Product\t\r")
            terminal.resize(80, 24)
            terminal.wait("Product launch")
            end = time.monotonic() + 0.8
            while time.monotonic() < end:
                terminal.pump()
            assert "Ledger audit" not in terminal.text, terminal.text
            (root / "delayed-project.txt").write_text(terminal.text)
            terminal.click("[Quit]")
            terminal.finish()
        finally:
            terminal.close()
        server.control(delay_ms=0)
        for service, major in [("hangar", 1), ("formation", 2)]:
            server.control(service=service, major=major)
            before = len(server.records())
            terminal = Terminal(args.binary.resolve(), arguments + ["--no-mouse"])
            try:
                terminal.wait_wrapped(f"reported {service} API {major}")
                assert all(row["path"].endswith("/meta") for row in server.records()[before:])
                terminal.quit()
            finally:
                terminal.close()
        assert all(row["method"] == "GET" for row in server.records())
        (root / "qualification.json").write_text(
            json.dumps(
                {
                    "scope": "Web response handlers over HTTPS; installed binary in real PTYs",
                    "all_thirteen_statuses": True,
                    "snapshot_paging": True,
                    "same_assignment_filters": True,
                    "keyboard_and_pointer": True,
                    "project_detail_and_board": True,
                    "resize_during_search": True,
                    "delayed_reads_leave_local_input_responsive": True,
                    "retained_failed_refresh": True,
                    "connection_guards": True,
                    "browse_only": True,
                    "terminal_restored": True,
                },
                indent=2,
            )
        )
    print(f"Formation read acceptance: {root}")


if __name__ == "__main__":
    main()
