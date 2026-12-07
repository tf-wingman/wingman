# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte", "httpx"]
# ///
"""Read one real, completed two-round Task through an installed Formation client.

This driver also runs on a remote client host; it requires no backend packages.
"""

import argparse
import hashlib
import json
import re
import ssl
import tempfile
from pathlib import Path

import httpx
from terminal_driver import Terminal


def navigate(terminal, label):
    terminal.send("m")
    terminal.click(label)


def capture(terminal, root, name):
    (root / f"{name}.txt").write_text(terminal.text)
    (root / f"{name}.ansi").write_text(terminal.output)


def read(terminal, root, base, ca_file, task_id, project_id):
    terminal.wait("1 Tasks")
    navigate(terminal, "Projects")
    terminal.click("Two-node immutable review proof")
    terminal.wait("Project Manager")
    terminal.click("[Project board]")
    terminal.wait("1 Tasks")
    terminal.click("Closed")
    terminal.click("Exercise two review")
    terminal.wait_wrapped("Task: " + task_id)
    terminal.send("h")
    terminal.wait("Entry 1 · Created")
    for sequence, kind in [
        (3, "Submitted"),
        (5, "Findings Submitted"),
        (7, "Fix Submitted"),
        (9, "Findings Submitted"),
        (11, "Fix Submitted"),
        (13, "Done"),
    ]:
        terminal.send("]]")
        terminal.wait(f"┌Entry {sequence} · {kind}")
        terminal.wait(
            "Author: "
            + (
                "Assignee"
                if sequence == 3
                else "Fixer"
                if sequence in (7, 11)
                else "Tester"
            )
        )
        if sequence in (3, 7, 11):
            value = {3: 1, 7: 2, 11: 3}[sequence]
            digest = hashlib.sha256(f"VALUE={value}\n".encode()).hexdigest()
            terminal.wait(digest)
        capture(terminal, root, f"entry-{sequence}")
    terminal.send("l\r")
    terminal.wait("Referenced Entry 11 · Fix Submitted")
    terminal.wait(hashlib.sha256(b"VALUE=3\n").hexdigest())
    terminal.send("\x1bv")
    terminal.wait("Task revision")
    terminal.send("\x155\t\r")
    terminal.wait("revision 5")
    terminal.send("b")
    terminal.wait("Findings Submitted")
    capture(terminal, root, "historical-payload")
    terminal.send("hc")
    terminal.wait("revision 13")
    terminal.send("\x1b")
    terminal.wait("1 Tasks")
    navigate(terminal, "Reports")
    terminal.wait("Done cohort: 1 Tasks · Median elapsed:")
    snapshot = re.search(r"Snapshot: ([0-9a-f-]{36})", terminal.text)
    assert snapshot, terminal.text
    snapshot = snapshot[1]
    with httpx.Client(
        base_url=base + "/", verify=ssl.create_default_context(cafile=ca_file)
    ) as api:
        response = api.get("reports", params={"snapshot": snapshot})
        response.raise_for_status()
        report = response.json()
    assert report["cohort_size"] == 1 and report["median_elapsed"]["value"] > 0, report
    assert sum(row["count"] for row in report["status_counts"]) == 1, report
    median = re.search(r"Median elapsed:((?: \d+[hms])+)", terminal.text)
    assert median, terminal.text
    displayed_seconds = sum(
        int(value) * {"h": 3600, "m": 60, "s": 1}[unit]
        for value, unit in re.findall(r"(\d+)([hms])", median[1])
    )
    assert abs(displayed_seconds - report["median_elapsed"]["value"]) <= 0.5, report
    capture(terminal, root, "reports")
    bucket = next(day for day in report["daily"] if day["done_count"] == 1)
    terminal.click(bucket["date"] + " Done")
    terminal.wait("1 Tasks")
    terminal.click("Closed")
    terminal.click("Exercise two review")
    terminal.wait_wrapped("Task: " + task_id)
    capture(terminal, root, "report-drilldown")
    terminal.send("\x1b")
    terminal.wait("1 Tasks")
    terminal.send("\x1b")
    terminal.wait("Reports · Daily Done")
    navigate(terminal, "Commander")
    terminal.wait("Formation service totals")
    terminal.wait("Current Projects")
    terminal.wait("Done · 7 days")
    capture(terminal, root, "commander")
    return {
        "task_id": task_id,
        "project_id": project_id,
        "report": report,
        "daily_drilldown_task_ids": [task_id],
        "history_sequences": [3, 5, 7, 9, 11, 13],
        "historical_revision": 5,
        "exact_submission_reference": 11,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca-file", type=Path, required=True)
    parser.add_argument("--report-directory", type=Path, required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--project-id", required=True)
    args = parser.parse_args()
    root = args.report_directory
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as profile:
        terminal = Terminal(
            args.binary.resolve(),
            [
                "--url",
                args.url,
                "--ca-file",
                str(args.ca_file),
                "--config",
                str(Path(profile) / "profile.toml"),
            ],
            columns=240,
            rows=48,
        )
        try:
            result = read(
                terminal, root, args.url, args.ca_file, args.task_id, args.project_id
            )
            terminal.quit()
        finally:
            capture(terminal, root, "last")
            terminal.close()
    (root / "qualification.json").write_text(json.dumps(result, indent=2))
    print(f"Formation live reader passed: {root}", flush=True)


if __name__ == "__main__":
    main()
