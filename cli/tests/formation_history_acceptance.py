# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Read the web lifecycle fixture through the installed Formation terminal client."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from formation_fixture import CERTIFICATES, ROOT, FormationFixture
from formation_read_acceptance import filter_values, uuid
from terminal_driver import Terminal


def revision(terminal, sequence):
    terminal.send("v")
    terminal.wait("Task revision")
    terminal.send(f"\x15{sequence}\t\r")
    terminal.wait(f"revision {sequence}")


def entry(terminal, sequence, kind):
    terminal.wait(f"┌Entry {sequence} · {kind}")


def advance(terminal, sequence, kind, count=1):
    terminal.send("]" * count)
    entry(terminal, sequence, kind)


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
            terminal.click("Closed")
            terminal.click("done · audit ledger")
            terminal.wait_wrapped("Task: " + uuid(108))
            terminal.send("h")
            entry(terminal, 1, "Created")
            advance(terminal, 4, "Submitted", 3)
            terminal.wait("Initial reconciliation is ready.")
            terminal.wait("Ledger <signed> final.pdf")
            terminal.click("4 · Submitted")
            terminal.click("[l Links]")
            terminal.click("Evaluation of this submission")
            terminal.wait("Referenced Entry 6 · Findings Submitted")
            terminal.wait("First check: rounding differs by one cent.")
            terminal.send("\x1b")
            entry(terminal, 4, "Submitted")
            advance(terminal, 8, "Fix Submitted", 4)
            terminal.wait("Tester 9 · Fixer")
            terminal.send("l")
            terminal.wait("Findings addressed")
            terminal.send("\r")
            terminal.wait("Referenced Entry 6 · Findings Submitted")
            terminal.send("\x1b")
            entry(terminal, 8, "Fix Submitted")
            terminal.send("l")
            terminal.wait("Evaluation of this submission")
            terminal.send("\x1b[B\r")
            terminal.wait("Referenced Entry 10 · Findings Submitted")
            terminal.wait("Tester 9 · Tester")
            terminal.send("\x1b")
            entry(terminal, 8, "Fix Submitted")
            advance(terminal, 14, "Done", 6)
            terminal.send("l\r")
            terminal.wait("Referenced Entry 12 · Fix Submitted")
            terminal.wait("Accepted reconciliation.pdf")
            terminal.resize(240, 48)
            terminal.wait("c" * 64)
            terminal.resize(160, 48)
            terminal.send("\x1b")
            advance(terminal, 16, "Correction", 2)
            terminal.wait("accepted amount is 150")
            terminal.send("l\r")
            terminal.wait("Referenced Entry 15 · Comment")
            terminal.wait("accepted amount is 105")
            terminal.send("\x1b")
            entry(terminal, 16, "Correction")
            revision(terminal, 4)
            terminal.send("b")
            terminal.wait("include the tax schedule")
            terminal.send("hc")
            terminal.wait("revision 16")
            entry(terminal, 1, "Created")
            terminal.resize(80, 24)
            entry(terminal, 1, "Created")
            (root / "narrow-history.txt").write_text(terminal.text)
            terminal.send("\x1b")
            terminal.wait("69 Tasks")
            terminal.send("\x1b[D" * 4 + "\r")
            terminal.wait_wrapped("Task: " + uuid(101))
            terminal.send("h")
            entry(terminal, 1, "Created")
            terminal.send("\x1b[6~")
            entry(terminal, 51, "Progress")
            terminal.send("\x1b[5~")
            entry(terminal, 50, "Progress")
            terminal.send("\x1b[B" * 2)
            terminal.wait("Audit evidence row 48")
            before = terminal.text
            correction = {
                "task_id": uuid(101), "id": uuid(801073), "sequence": 73,
                "kind": "correction", "role": "assignee",
                "actor": {"kind": "agent", "id": uuid(1010)},
                "at": "2026-12-03T11:30:00Z",
                "from_status": "in_progress", "to_status": "in_progress",
                "payload": {"comment": "Corrected evidence row 18.", "attachments": []},
                "links": {"supersedes_entry_id": uuid(801020)}, "conversation_ref": None,
            }
            server.control(append_entry=correction)
            terminal.wait("1 new entries", timeout=12)
            entry(terminal, 50, "Progress")
            assert "Audit evidence row 48" in terminal.text, (before, terminal.text)
            terminal.send("c")
            terminal.wait("revision 73")
            terminal.send("\x1b[6~")
            entry(terminal, 51, "Progress")
            advance(terminal, 73, "Correction", 22)
            server.control(fail_history=True)
            terminal.send("l\r")
            terminal.wait("History temporarily unavailable")
            entry(terminal, 73, "Correction")
            server.control(fail_history=False)
            terminal.send("l\r")
            terminal.wait("Referenced Entry 20 · Progress")
            terminal.send("\x1b[F")
            terminal.wait("Audit evidence row 18")
            terminal.send("\x1b")
            entry(terminal, 73, "Correction")
            terminal.send("r")
            entry(terminal, 73, "Correction")
            (root / "paged-history.txt").write_text(terminal.text)
            terminal.send("\x1b")
            terminal.resize(160, 48)
            filter_values(terminal, [uuid(1), "", "", "", "cancelled", "", "", "", ""])
            terminal.wait("1 Tasks")
            terminal.click("Closed")
            terminal.click("cancelled · audit ledger")
            terminal.wait("Unknown node")
            terminal.wait("Task-wide stop: confirmed")
            terminal.send("h")
            revision(terminal, 7)
            terminal.send("b")
            terminal.wait("Not confirmed")
            terminal.send("l")
            terminal.wait_gone("Successor Task")
            terminal.send("c")
            terminal.wait("Task-wide stop: confirmed")
            terminal.send("h")
            entry(terminal, 1, "Created")
            advance(terminal, 8, "Cancelled", 7)
            terminal.send("l")
            terminal.wait("Successor Task")
            terminal.send("\r")
            terminal.wait_wrapped("Task: " + uuid(113))
            terminal.wait("Worker 14")
            terminal.send("\x1b")
            entry(terminal, 8, "Cancelled")
            terminal.send("\x1b")
            terminal.wait("1 Tasks")
            terminal.wait("cancelled · audit ledger")
            filter_values(terminal, [uuid(1), "", "", "", "blocked", "", "", "", ""])
            terminal.wait("1 Tasks")
            terminal.click("blocked · audit ledger")
            terminal.wait_wrapped("Task: " + uuid(110))
            terminal.send("h")
            entry(terminal, 1, "Created")
            advance(terminal, 3, "Provider Safety Stop", 2)
            terminal.send("\x1b[F")
            terminal.wait("Provider safety setting stopped the turn.")
            terminal.quit()
        finally:
            terminal.close()
        records = server.records()
        assert all(row["method"] == "GET" for row in records)
        history = [parse_qs(urlsplit(row["path"]).query)
                   for row in records if "/history?" in row["path"]]
        assert all(int(query["limit"][0]) <= 100 for query in history)
        assert any(query["sequence"] == ["4"] for query in history)
        assert any(query["limit"] == ["100"] for query in history)
        (root / "qualification.json").write_text(json.dumps({
            "scope": "Installed client, real PTY; same HTTPS lifecycle handlers as web",
            "roles_and_repeated_test_fix_rounds": True,
            "correction_preserves_original": True,
            "revision_pinned_paging": True,
            "new_entries_keep_reader_anchor": True,
            "bounded_off_page_reference": True,
            "failed_reference_keeps_reading_position": True,
            "stop_request_and_confirmation": True,
            "successor_returns_to_filtered_card": True,
            "terminal_blocked": True,
            "narrow_and_wide": True,
            "read_only_and_terminal_restored": True,
        }, indent=2))
    print(f"Formation history acceptance: {root}")


if __name__ == "__main__":
    main()
