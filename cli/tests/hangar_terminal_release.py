# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Installed Hangar terminal release checks against a bounded HTTPS scale fixture."""

import argparse
import copy
import json
import os
import shlex
import signal
import ssl
import statistics
import subprocess
import tempfile
import termios
import time
from pathlib import Path
from uuid import uuid4

import pexpect
from hangar_catalog_acceptance import wait_absent
from hangar_read_acceptance import ROOT, FixtureServer, click
from terminal_driver import Terminal

THEMES = [
    "material-light",
    "material-dark",
    "monokai-light",
    "monokai-dark",
    "solarized-light",
    "solarized-dark",
]


class ScaleServer(FixtureServer):
    def __init__(self, certificates):
        super().__init__(certificates)
        template = self.nodes["items"][1]
        self.nodes["items"].extend(
            copy.deepcopy(template)
            | {
                "id": f"019b2a9e-c600-7000-8000-{100000 + index:012}",
                "ssh": {"user": "owner", "host": f"scale-{index:05}", "port": 22},
            }
            for index in range(4, 10_000)
        )
        self.limits = []
        original_error = self.server.handle_error

        def handle_error(request, address):
            import sys

            if isinstance(
                sys.exception(), (BrokenPipeError, ConnectionResetError, ssl.SSLError)
            ):
                return  # A superseded client read deliberately closes its socket.
            original_error(request, address)

        self.server.handle_error = handle_error

    def read(self, path, query):
        if path != "nodes":
            return None
        self.limits.append(int(query.get("limit", [50])[0]))
        assert self.limits[-1] <= 100
        time.sleep(self.delay)
        start = int(query.get("cursor", [0])[0])
        end = start + self.limits[-1]
        return (
            200,
            self.nodes
            | {
                "items": self.nodes["items"][start:end],
                "next_cursor": str(end) if end < 10_000 else None,
                "snapshot": "fixed-10000-records",
            },
            '"membership-1"',
        )


def settle(terminal, seconds=0.8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        terminal.pump()


def resize(terminal, columns, rows):
    terminal.resize(columns, rows)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        terminal.pump()
        if "[Quit]" in terminal.screen.display[-1][-10:]:
            return
    raise AssertionError(f"Resize did not repaint {columns}x{rows}\n{terminal.text}")


def restored_exit(terminal, status):
    terminal.process.expect(pexpect.EOF, timeout=5)
    terminal.output += terminal.process.before
    modes = termios.tcgetattr(terminal.process.child_fd)
    assert modes[3] & termios.ICANON and modes[3] & termios.ECHO
    terminal.process.close()
    assert terminal.process.exitstatus == status, terminal.output
    for mode in ["\x1b[?1049l", "\x1b[?2004l", "\x1b[?25h", "\x1b[?1006l"]:
        assert mode in terminal.output, f"Mode not restored: {mode!r}"


def regular(binary, server, certificates, temporary, columns, rows, idle_seconds):
    profile = temporary / f"regular-{columns}.toml"
    profile.write_text(
        '[profiles.default.hangar]\ntheme="solarized-dark"\nmotion=false\n'
    )
    terminal = Terminal(
        binary,
        [
            "--url",
            server.base,
            "--ca-file",
            str(certificates / "ca.pem"),
            "--config",
            str(profile),
        ],
        columns=columns,
        rows=rows,
        environment={"TERM": "xterm", "COLORTERM": "", "NO_COLOR": None},
    )
    terminal.process.delaybeforesend = 0
    try:
        terminal.wait("owner@atlantis")
        samples = []
        for _ in range(30):
            terminal.send("r")
            started = time.perf_counter()
            terminal.send("?")
            terminal.wait("Hangar controls")
            samples.append((time.perf_counter() - started) * 1000)
            terminal.send("\x1b")
            wait_absent(terminal, "Hangar controls")
        p95 = statistics.quantiles(samples, n=100)[94]
        assert p95 < 50, samples
        settle(terminal, 1)
        assert "refreshing" not in terminal.text
        output = 0
        until = time.monotonic() + idle_seconds
        while time.monotonic() < until:
            output += len(terminal.pump())
        assert output == 0, output
        terminal.send("\x1b[6~")
        terminal.wait("scale-00050")
        terminal.send("\x1b[5~")
        terminal.wait("owner@atlantis")
        click(terminal, "owner@atlantis")
        terminal.wait("Node ID:")
        node_id = server.nodes["items"][0]["id"]
        terminal.wait(node_id)
        other = (160, 48) if columns == 80 else (80, 24)
        resize(terminal, *other)
        terminal.wait(node_id)
        resize(terminal, columns, rows)
        terminal.wait(node_id)
        os.kill(terminal.process.pid, signal.SIGTSTP)
        until = time.monotonic() + 5
        state = ""
        while time.monotonic() < until:
            state = subprocess.check_output(
                ["ps", "-o", "stat=", "-p", str(terminal.process.pid)], text=True
            )
            if "T" in state:
                break
            terminal.pump()
        assert "T" in state
        modes = termios.tcgetattr(terminal.process.child_fd)
        assert modes[3] & termios.ICANON and modes[3] & termios.ECHO
        os.kill(terminal.process.pid, signal.SIGCONT)
        terminal.wait(node_id)
        terminal.send("?")
        terminal.wait("Hangar controls")
        terminal.send("\x1b")
        wait_absent(terminal, "Hangar controls")
        terminal.send("\x1b")
        terminal.wait("Records · focused")
        terminal.send("a")
        terminal.wait("SSH hostname")
        terminal.send("operator\tkept-host")
        resize(terminal, *other)
        terminal.wait("kept-host")
        terminal.send("\x03")
        terminal.wait("Discard draft and quit?")
        terminal.send("\x1b")
        terminal.wait("kept-host")
        wait_absent(terminal, "Discard draft and quit?")
        terminal.send("\x03")
        terminal.wait("Discard draft and quit?")
        terminal.send("\r")
        restored_exit(terminal, 0)
        return {
            "columns": columns,
            "rows": rows,
            "api_delay_ms": 500,
            "server_records": 10_000,
            "p95_input_to_paint_ms": round(p95, 2),
            "idle_seconds": idle_seconds,
            "idle_output_bytes": output,
            "bounded_paging": True,
            "mouse_and_resize": True,
            "suspend_resume": True,
            "dialog_interrupt_and_restore": True,
        }
    finally:
        terminal.close()


def themes(binary, server, certificates, temporary, directory):
    snapshots = []
    for theme in THEMES:
        for depth, environment in [
            (
                "truecolor",
                {"TERM": "xterm-256color", "COLORTERM": "truecolor", "NO_COLOR": None},
            ),
            ("256", {"TERM": "xterm-256color", "COLORTERM": "", "NO_COLOR": None}),
            ("16", {"TERM": "xterm", "COLORTERM": "", "NO_COLOR": None}),
            ("mono", {"TERM": "xterm", "COLORTERM": "", "NO_COLOR": "1"}),
        ]:
            profile = temporary / "themes.toml"
            profile.write_text(
                f'[profiles.default.hangar]\ntheme="{theme}"\nmotion=false\n'
            )
            terminal = Terminal(
                binary,
                [
                    "--url",
                    server.base,
                    "--ca-file",
                    str(certificates / "ca.pem"),
                    "--config",
                    str(profile),
                    "--no-mouse",
                ],
                environment=environment,
            )
            try:
                terminal.wait("owner@atlantis")
                terminal.send("a")
                terminal.wait("SSH hostname")
                name = f"{theme}-{depth}"
                (directory / f"{name}.txt").write_text(terminal.text)
                (directory / f"{name}.ansi").write_text(terminal.output)
                terminal.send("\x03")
                terminal.wait("Discard draft and quit?")
                terminal.send("\r")
                restored_exit(terminal, 0)
                snapshots.append(name)
            finally:
                terminal.close()
    return snapshots


def tmux(binary, server, certificates, temporary, directory):
    socket = "wingman-hangar-" + uuid4().hex
    command = shlex.join(
        [
            str(binary),
            "--url",
            server.base,
            "--ca-file",
            str(certificates / "ca.pem"),
            "--config",
            str(temporary / "tmux.toml"),
        ]
    )
    client = ["tmux", "-L", socket]
    subprocess.run(
        client
        + [
            "-f",
            "/dev/null",
            "new-session",
            "-d",
            "-s",
            "hangar",
            "-x",
            "80",
            "-y",
            "24",
            command,
        ],
        check=True,
    )
    subprocess.run(client + ["set-option", "-g", "status", "off"], check=True)
    subprocess.run(client + ["set-option", "-g", "mouse", "on"], check=True)
    terminal = Terminal("tmux", ["-L", socket, "attach-session", "-t", "hangar"])
    try:
        terminal.wait("owner@atlantis")
        click(terminal, "owner@atlantis")
        terminal.wait("Node ID:")
        terminal.resize(160, 48)
        until = time.monotonic() + 5
        captured = ""
        while time.monotonic() < until:
            terminal.pump()
            captured = subprocess.check_output(
                client + ["capture-pane", "-p", "-t", "hangar"], text=True
            )
            if len(captured.splitlines()) == 48 and "Node ID:" in captured:
                break
        assert len(captured.splitlines()) == 48 and "Node ID:" in captured
        (directory / "tmux.txt").write_text(captured)
        terminal.send("\x1b")
        terminal.wait("Records · focused")
        terminal.send("\x10")
        terminal.wait("Actions · Enter / Esc")
        terminal.send("\x1b")
        wait_absent(terminal, "Actions · Enter / Esc")
        terminal.quit()
    finally:
        terminal.close()
        subprocess.run(client + ["kill-server"], check=False, capture_output=True)


def handled_failure(binary, server, certificates, temporary):
    profile = temporary / "invalid-theme.toml"
    profile.write_text('[profiles.default.hangar]\ntheme="unknown-theme"\n')
    terminal = Terminal(
        binary,
        [
            "--url",
            server.base,
            "--ca-file",
            str(certificates / "ca.pem"),
            "--config",
            str(profile),
        ],
    )
    try:
        restored_exit(terminal, 1)
    finally:
        terminal.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--report-directory", type=Path, required=True)
    parser.add_argument("--idle-seconds", type=float, default=30)
    arguments = parser.parse_args()
    subprocess.run(["node", "tests/prepare.mjs"], cwd=ROOT / "frontend", check=True)
    arguments.report_directory.mkdir(parents=True, exist_ok=True)
    with (
        ScaleServer(Path("/srv/build/wingman-implementation/web")) as server,
        tempfile.TemporaryDirectory() as temporary,
    ):
        temporary, certificates = (
            Path(temporary),
            Path("/srv/build/wingman-implementation/web"),
        )
        server.delay = 0.5
        regular_results = []
        for columns, rows in [(80, 24), (160, 48)]:
            result = regular(
                arguments.binary.resolve(),
                server,
                certificates,
                temporary,
                columns,
                rows,
                arguments.idle_seconds,
            )
            regular_results.append(result)
            print(json.dumps(result), flush=True)
        server.delay = 0
        snapshots = themes(
            arguments.binary.resolve(),
            server,
            certificates,
            temporary,
            arguments.report_directory,
        )
        tmux(
            arguments.binary.resolve(),
            server,
            certificates,
            temporary,
            arguments.report_directory,
        )
        handled_failure(arguments.binary.resolve(), server, certificates, temporary)
        assert not server.writes
        assert set(server.limits) == {50}
        report = {
            "scope": "installed binary, HTTPS fixture, real PTYs and attached isolated tmux",
            "binary": str(arguments.binary.resolve()),
            "regular": regular_results,
            "themes_and_depths": snapshots,
            "tmux": "passed",
            "handled_failure_restore": "passed",
            "max_response_page_size": max(server.limits),
            "page_cache_limit": 4,
            "cursor_history_limit": 64,
        }
        (arguments.report_directory / "qualification.json").write_text(
            json.dumps(report, indent=2)
        )
    print(f"Hangar terminal release: {arguments.report_directory}")


if __name__ == "__main__":
    main()
