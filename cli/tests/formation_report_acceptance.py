# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Installed Formation charts consume the browser's HTTPS report and Commander handlers."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from formation_fixture import CERTIFICATES, ROOT, FormationFixture
from formation_read_acceptance import uuid
from terminal_driver import Terminal


def navigate(terminal, label):
    terminal.send("m")
    terminal.click(label)


def filters(terminal, values):
    terminal.send("/")
    terminal.wait("Report filters")
    for value in values:
        terminal.send("\x15" + value + "\t")
    terminal.send("\r")


def last_board(server):
    return [row for row in server.records() if "/board?" in row["path"]][-1]


def query(row):
    return parse_qs(urlsplit(row["path"]).query)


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
            navigate(terminal, "Reports")
            terminal.wait("Done cohort: 2 Tasks · Median elapsed: 2h")
            terminal.wait("2026-12-01 inclusive → 2026-12-08 exclusive")
            report = [row for row in server.records() if "/reports" in row["path"]][-1]
            assert "limit" not in query(report)
            server.control(move_task=uuid(108))
            terminal.click("2026-12-02 Done")
            terminal.wait("1 Tasks")
            terminal.wait("done · audit ledger")
            mouse_board = last_board(server)
            assert mouse_board["snapshot"] == report["snapshot"]
            assert mouse_board["task_ids"] == [uuid(108)]
            terminal.send("\x1b")
            terminal.wait("Done cohort: 2 Tasks · Median elapsed: 2h")
            terminal.send("\r")
            terminal.wait("1 Tasks")
            keyboard_board = last_board(server)
            assert keyboard_board["snapshot"] == mouse_board["snapshot"]
            assert keyboard_board["task_ids"] == mouse_board["task_ids"]
            terminal.send("\x1b")
            terminal.wait("Done cohort: 2 Tasks")
            terminal.click("2026-12-03 Done")
            terminal.wait("Completed tax review")
            assert last_board(server)["task_ids"] == [uuid(168)]
            terminal.send("\x1b")
            terminal.wait("Done cohort: 2 Tasks")
            terminal.click("Status · Created")
            terminal.wait("56 Tasks")
            assert query(last_board(server))["snapshot"] == [report["snapshot"]]
            terminal.send("\x1b")
            terminal.wait("Done cohort: 2 Tasks")
            filters(terminal, ["", "", "", "", "2026-12-04", "2026-12-05"])
            terminal.wait("Done cohort: 0 Tasks · Median elapsed: Unavailable")
            terminal.wait("No Tasks reached Done in this range.")
            terminal.wait("Status · Done")
            terminal.click("2026-12-04 Done")
            terminal.wait("0 Tasks")
            assert last_board(server)["task_ids"] == []
            terminal.send("\x1b")
            terminal.wait("Done cohort: 0 Tasks")
            filters(terminal, ["", uuid(1680), "assignee", uuid(31), "2026-12-01", "2026-12-08"])
            terminal.wait("Done cohort: 1 Tasks · Median elapsed: 3h")
            terminal.click("2026-12-03 Done")
            terminal.wait("1 Tasks")
            selected = query(last_board(server))
            assert selected["participant_id"] == [uuid(1680)]
            assert selected["role"] == ["assignee"]
            assert selected["node_id"] == [uuid(31)]
            assert last_board(server)["task_ids"] == [uuid(168)]
            terminal.send("\x1b")
            terminal.wait("Median elapsed: 3h")
            before = len(server.records())
            filters(terminal, ["", "", "", "", "2026-12-08", "2026-12-08"])
            terminal.wait("end date after the start")
            assert len(server.records()) == before
            terminal.send("\x1b")
            terminal.wait_gone("Until (UTC date, exclusive)")
            server.control(fail_report=True)
            terminal.send("r")
            terminal.wait("Reports temporarily unavailable")
            terminal.wait("Median elapsed: 3h")
            server.control(fail_report=False)
            terminal.send("r")
            terminal.wait_gone("Reports temporarily unavailable")
            terminal.wait("Median elapsed: 3h")
            terminal.resize(80, 24)
            terminal.wait("Median elapsed: 3h")
            terminal.send("\x1b[F")
            terminal.wait("Status · Cancelled")
            (root / "narrow-report.txt").write_text(terminal.text)
            navigate(terminal, "Commander")
            terminal.wait("Formation service totals")
            terminal.wait("Current Projects")
            terminal.wait("Working Tasks")
            terminal.wait("Done · 7 days")
            terminal.wait("2026-12-01 Done")
            assert any("0 tasks · measured" in row for row in terminal.screen.display)
            commander = [row for row in server.records() if "/commander" in row["path"]][-1]
            values = {row["code"]: row["value"] for row in commander["metrics"]}
            assert values == {"project_count": 2, "working_task_count": 4, "done_7d": 2}
            terminal.click("Done · 7 days")
            terminal.wait("2 Tasks")
            assert set(last_board(server)["task_ids"]) == {uuid(108), uuid(168)}
            terminal.send("\x1b")
            terminal.wait("Formation service totals")
            terminal.send("\x1b[H\r")
            terminal.wait("Ledger audit")
            terminal.wait("Product launch")
            navigate(terminal, "Commander")
            terminal.wait("Formation service totals")
            terminal.wait_gone("Refreshing…")
            position = next(index for index, row in enumerate(terminal.screen.display)
                            if "Working Tasks" in row)
            server.control(delay_ms=500)
            terminal.send("r")
            terminal.wait("Refreshing…")
            assert "Working Tasks" in terminal.screen.display[position]
            terminal.wait_gone("Refreshing…")
            assert "Working Tasks" in terminal.screen.display[position]
            terminal.click("Working Tasks")
            terminal.wait("Reports · Daily Done")
            report = [row for row in server.records() if "/reports" in row["path"]][-1]
            assert query(report)["snapshot"][0] in {
                row["metrics"][1]["drill_down"]["query"]["snapshot"]
                for row in server.records() if "/commander" in row["path"]
            }
            (root / "commander-report.txt").write_text(terminal.text)
            server.control(delay_ms=500)
            terminal.send("r?")
            terminal.wait("Keys", timeout=0.4)
            terminal.send("\x1b")
            terminal.wait_gone("Keys")
            terminal.resize(160, 48)
            terminal.wait("Reports · Daily Done")
            terminal.quit()
        finally:
            terminal.close()
        assert all(row["method"] == "GET" for row in server.records())
        (root / "qualification.json").write_text(json.dumps({
            "scope": "Installed binary in a real PTY; browser report handlers over HTTPS",
            "same_day_keyboard_and_pointer_ids": mouse_board["task_ids"],
            "snapshot_preserved_after_task_changed": True,
            "daily_and_status_drilldowns": True,
            "empty_window_and_null_median": True,
            "same_assignment_filters": True,
            "invalid_range_does_not_request": True,
            "failed_refresh_retains_observation": True,
            "commander_service_totals_and_measured_zero": True,
            "commander_project_report_and_board_drills": True,
            "narrow_and_wide_keyboard_pointer": True,
            "delayed_network_keeps_help_responsive": True,
            "get_only_and_terminal_restored": True,
        }, indent=2))
    print(f"Formation report acceptance: {root}")


if __name__ == "__main__":
    main()
