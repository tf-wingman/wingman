# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Commander totals, missing coverage and published drill-downs in a real PTY."""

import argparse
import copy
import json
import subprocess
import tempfile
import time
from pathlib import Path

from hangar_read_acceptance import (
    FIXTURE,
    ROOT,
    FixtureServer,
    click,
    coordinates,
    mouse_quit,
)
from terminal_driver import Terminal


class CommanderServer(FixtureServer):
    def __init__(self, certificates):
        super().__init__(certificates)
        self.summary = copy.deepcopy(FIXTURE["commander"])
        self.failed = False
        self.commander_delay = 0

    def read(self, path, query):
        if path != "commander":
            return None
        time.sleep(self.commander_delay)
        if self.failed:
            return (
                503,
                {
                    "code": "summary_unavailable",
                    "message": "Commander temporarily unavailable",
                },
                '"unavailable"',
            )
        return 200, copy.deepcopy(self.summary), '"commander-1"'


def navigate(terminal, keyboard, section, current):
    if keyboard:
        terminal.send("m" + ("\x1b[B" * ((section - current) % 8)) + "\r")
    else:
        click(terminal, "[Menu]")
        click(terminal, "Commander")
    terminal.wait("Reported tokens · 7 days: 1,800,000")


def journey(binary, certificates, temporary, keyboard):
    with CommanderServer(certificates) as server:
        terminal = Terminal(
            binary,
            [
                "--url",
                server.base,
                "--ca-file",
                str(certificates / "ca.pem"),
                "--config",
                str(temporary / f"commander-{keyboard}.toml"),
            ]
            + (["--no-mouse"] if keyboard else []),
        )
        try:
            terminal.wait("owner@endurance")
            navigate(terminal, keyboard, 6, 0)
            terminal.wait("partial · 1/3 turns reporting")
            terminal.wait("█?_____")
            assert terminal.text.count("[Open]") == 2
            if keyboard:
                terminal.send("\t" * 6 + "\r")
            else:
                click(terminal, "Registered agents: 32")
            terminal.wait("Idle worker")
            terminal.wait("Ended reviewer")
            navigate(terminal, keyboard, 6, 1)
            if keyboard:
                terminal.send("\t" * 7 + "\r")
            else:
                click(terminal, "Reachable nodes: 2")
            terminal.wait("owner@endurance")
            navigate(terminal, keyboard, 6, 0)
            if keyboard:
                terminal.send("\x1b[H" + "j" * 10)
            else:
                terminal.send("\x1b[<65;5;17M" * 4)
            terminal.wait("2026-12-02")
            terminal.wait("Unknown · missing · 0/1 turns reporting")
            if keyboard:
                terminal.send("\x1b[F")
            else:
                terminal.send("\x1b[<65;5;17M" * 12)
            terminal.wait("2026-12-07")
            terminal.wait("0 · measured · 0/0 turns reporting")
            terminal.resize(160, 48)
            terminal.wait("2026-12-07")
            terminal.wait("1,800,000")
            server.failed = True
            if keyboard:
                terminal.send("r")
            else:
                click(terminal, "[r Refresh]")
            terminal.wait("Commander temporarily unavailable")
            terminal.wait("Last timestamped view retained")
            assert "1,800,000" in terminal.text
            server.failed = False
            if keyboard:
                terminal.send("r")
            else:
                click(terminal, "[r Refresh]")
            terminal.wait("partial · 1/3 turns reporting")
            if not keyboard:
                # A changed published filter cannot receive a press made before
                # the refreshed summary arrived, even if the count is unchanged.
                server.commander_delay = 0.3
                click(terminal, "[r Refresh]")
                x, y = coordinates(terminal, "Registered agents: 32")
                terminal.send(f"\x1b[<0;{x};{y}M")
                server.summary["as_of"] = "2026-12-07T09:00:00Z"
                server.summary["metrics"][0]["drill_down"]["query"] = {"status": "idle"}
                terminal.wait("Observed: 2026-12-07T09:00:00Z")
                before = len(server.requests)
                terminal.send(f"\x1b[<0;{x};{y}m")
                deadline = time.monotonic() + 0.25
                while time.monotonic() < deadline:
                    terminal.pump()
                assert len(server.requests) == before
                assert "Reported tokens · 7 days" in terminal.text
                click(terminal, "Registered agents: 32")
                terminal.wait("Idle worker")
                assert any("status=idle" in path for _, path in server.requests)
            if keyboard:
                terminal.quit()
            else:
                mouse_quit(terminal)
        finally:
            terminal.close()
        assert not server.writes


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
                "scope": "HTTPS web fixtures and real PTY; no native provider telemetry",
                "keyboard_and_mouse_count_drilldowns": True,
                "absolute_reported_totals": True,
                "independent_coverage_and_missing_zero_distinction": True,
                "daily_sparkline_and_detail": True,
                "timestamped_view_retained_on_failure": True,
                "held_pointer_invalidated_on_changed_drilldown": True,
            },
            indent=2,
        )
    )
    print(f"Hangar Commander acceptance: {arguments.report}")


if __name__ == "__main__":
    main()
