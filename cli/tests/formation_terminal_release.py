# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Qualify Formation's installed terminal against 10,000 browser-backed Task records."""

import argparse
import json
import os
import shlex
import signal
import statistics
import subprocess
import tempfile
import termios
import time
from pathlib import Path
from uuid import uuid4

from formation_fixture import CERTIFICATES, ROOT, FormationFixture
from terminal_driver import Terminal

THEMES = [
    "material-light",
    "material-dark",
    "monokai-light",
    "monokai-dark",
    "solarized-light",
    "solarized-dark",
]


def arguments(server, profile):
    return [
        "--url",
        server.base,
        "--ca-file",
        str(CERTIFICATES / "ca.pem"),
        "--config",
        str(profile),
    ]


def settle(terminal, seconds=0.2):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        terminal.pump()


def resize(terminal, columns, rows):
    terminal.resize(columns, rows)
    until = time.monotonic() + 5
    while time.monotonic() < until:
        terminal.pump()
        footer = terminal.screen.display[-2]
        if "[Quit]" in footer and footer.index("[Quit]") >= columns * 4 // 5 - 2:
            return
    raise AssertionError(f"Resize did not repaint {columns} by {rows}\n{terminal.text}")


def reader_anchor(terminal):
    for index, row in enumerate(terminal.screen.display):
        if "┌Entry 1" in row:
            column = row.index("┌Entry 1")
            return terminal.screen.display[index + 1][column + 1 :].split("│")[0].strip()
    raise AssertionError(f"No history reader\n{terminal.text}")


def idle(terminal, seconds):
    settle(terminal)
    size = 0
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        size += len(terminal.pump())
    assert size == 0, size
    return size


def latency(terminal):
    terminal.process.delaybeforesend = 0
    values = []
    for _ in range(30):
        terminal.send("r")
        start = time.perf_counter()
        terminal.send("?")
        terminal.wait("Keys")
        values.append((time.perf_counter() - start) * 1000)
        terminal.send("\x1b")
        terminal.wait_gone("Keys")
    p95 = statistics.quantiles(values, n=100)[94]
    assert p95 < 50, values
    terminal.wait_gone("refreshing")
    settle(terminal, 0.6)
    return round(p95, 2)


def page(terminal, server, previous=False):
    before = len(server.records())
    terminal.send("\x1b[5~" if previous else "\x1b[6~")
    until = time.monotonic() + 5
    while time.monotonic() < until:
        terminal.pump(0.01)
        records = [
            row
            for row in server.records()[before:]
            if "/tasks?" in row["path"] and row["status"] == 200
        ]
        if records:
            row = records[-1]
            assert row["item_count"] <= 25
            terminal.wait(row["task_ids"][0][-8:])
            return row
    raise AssertionError(f"No completed lane page\n{terminal.text}")


def suspend(terminal, *, keyboard=False, pid=None, tty=None, foreground=False):
    pid = pid or terminal.process.pid
    if keyboard:
        terminal.send("\x1a")
    else:
        os.kill(pid, signal.SIGTSTP)
    until = time.monotonic() + 5
    state = ""
    while time.monotonic() < until:
        terminal.pump()
        state = subprocess.check_output(["ps", "-o", "stat=", "-p", str(pid)], text=True)
        if "T" in state:
            break
    assert "T" in state, state
    if tty:
        descriptor = os.open(tty, os.O_RDWR | os.O_NOCTTY)
    else:
        descriptor = terminal.process.child_fd
    try:
        modes = termios.tcgetattr(descriptor)
        assert modes[3] & termios.ICANON and modes[3] & termios.ECHO
    finally:
        if tty:
            os.close(descriptor)
    if foreground:
        terminal.send("fg\r")
    else:
        os.kill(pid, signal.SIGCONT)
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if "Menu" in terminal.pump():
            break
    else:
        raise AssertionError("The resumed client did not repaint")
    terminal.send("?")
    terminal.wait("Keys")
    terminal.send("\x1b")
    terminal.wait_gone("Keys")


def regular(binary, server, temporary, directory, columns, rows, idle_seconds):
    profile = temporary / f"regular-{columns}.toml"
    profile.write_text('[profiles.default.formation]\ntheme="solarized-dark"\nmotion=false\n')
    terminal = Terminal(binary, arguments(server, profile), columns=columns, rows=rows)
    try:
        terminal.wait("10000 Tasks")
        p95 = latency(terminal)
        print(json.dumps({"columns": columns, "p95_input_to_paint_ms": p95}), flush=True)
        page(terminal, server)
        terminal.send("\x1b[5~")
        terminal.wait("00000100")
        server.control(delay_ms=0)
        memory = []
        for index in range(80):
            page(terminal, server)
            if index in [9, 39, 79]:
                memory.append(
                    int(
                        subprocess.check_output(
                            ["ps", "-o", "rss=", "-p", str(terminal.process.pid)], text=True
                        )
                    )
                )
        assert memory[-1] - memory[0] < 8 * 1024, memory
        for _ in range(64):
            page(terminal, server, previous=True)
        terminal.send("\x1b[5~")
        terminal.wait("00000100")
        terminal.click("00000100")
        terminal.wait_wrapped("Task: 019b2a9e-c600-7000-8000-000000000100")
        terminal.send("h")
        terminal.wait("Entry 1 · Created")
        terminal.send("\x1b[B" * 2)
        settle(terminal)
        body_anchor = reader_anchor(terminal)
        other = (160, 48) if columns == 80 else (80, 24)
        resize(terminal, *other)
        terminal.wait("Entry 1 · Created")
        assert reader_anchor(terminal) == body_anchor
        suspend(terminal)
        suspend(terminal, keyboard=True)
        resize(terminal, columns, rows)
        terminal.wait("Entry 1 · Created")
        anchor = terminal.text
        history_idle = idle(terminal, idle_seconds) if columns == 80 else None
        assert terminal.text == anchor
        terminal.send("\x1b")
        terminal.wait("10000 Tasks")
        idle_bytes = idle(terminal, idle_seconds)
        server.control(fail_board=True)
        terminal.send("r")
        terminal.wait("Board temporarily unavailable")
        terminal.wait("10000 Tasks")
        server.control(fail_board=False)
        terminal.send("r")
        terminal.wait_gone("Board temporarily unavailable")
        terminal.wait("10000 Tasks")
        (directory / f"regular-{columns}.txt").write_text(terminal.text)
        terminal.send("\x03")
        terminal.finish()
        return {
            "columns": columns,
            "rows": rows,
            "server_tasks": 10000,
            "api_delay_ms": 500,
            "p95_input_to_paint_ms": p95,
            "idle_seconds": idle_seconds,
            "board_idle_bytes": idle_bytes,
            "history_idle_bytes": history_idle,
            "rss_kib_at_page_10_40_80": memory,
            "paging_sweep": 80,
            "previous_cursor_recovery": True,
            "snapshot_page_limit": 25,
            "resize_with_history_anchor": True,
            "external_and_keyboard_suspend": True,
            "failure_and_recovery": True,
            "interrupt_restores_terminal": True,
        }
    finally:
        terminal.close()


def theme_matrix(binary, server, temporary, directory):
    cases = []
    for theme in THEMES:
        for depth, environment in [
            ("truecolor", {"TERM": "xterm-256color", "COLORTERM": "truecolor", "NO_COLOR": None}),
            ("256", {"TERM": "xterm-256color", "COLORTERM": "", "NO_COLOR": None}),
            ("16", {"TERM": "xterm", "COLORTERM": "", "NO_COLOR": None}),
            ("mono", {"TERM": "xterm", "COLORTERM": "", "NO_COLOR": "1"}),
        ]:
            profile = temporary / "theme.toml"
            profile.write_text(f'[profiles.default.formation]\ntheme="{theme}"\nmotion=false\n')
            terminal = Terminal(
                binary, arguments(server, profile) + ["--no-mouse"], environment=environment
            )
            name = f"{theme}-{depth}"
            try:
                captures = []
                terminal.wait("10000 Tasks")
                captures.append(terminal.text)
                terminal.send("\r")
                terminal.wait_wrapped("Task: 019b2a9e-c600-7000-8000-000000000100")
                terminal.send("h")
                terminal.wait("Entry 1 · Created")
                captures.append(terminal.text)
                terminal.send("\x1b")
                terminal.wait("10000 Tasks")
                terminal.send("\x10")
                terminal.wait("Actions")
                terminal.send("\x1b[B" * 2 + "\r")
                terminal.wait("Done cohort: 2 Tasks")
                captures.append(terminal.text)
                terminal.send("m\x1b[B\x1b[B\r")
                terminal.wait("Formation Config")
                terminal.wait("Effective: 8 turns")
                captures.append(terminal.text)
                terminal.send("e")
                terminal.wait("Concurrent turns")
                captures.append(terminal.text)
                terminal.send("\x1b")
                terminal.wait_gone("Concurrent turns")
                terminal.send("\x10")
                terminal.wait("Actions")
                terminal.send("\x1b[B" * 3 + "\r")
                terminal.wait("Formation service totals")
                terminal.wait("Done · 7 days")
                captures.append(terminal.text)
                (directory / f"{name}.txt").write_text("\n\n".join(captures))
                (directory / f"{name}.ansi").write_text(terminal.output)
                terminal.quit()
                cases.append(name)
            finally:
                terminal.close()
            server.control(reset_snapshots=True)
    return cases


def tmux(binary, server, temporary, directory):
    socket = "wingman-formation-" + uuid4().hex
    client = ["tmux", "-L", socket]
    command = shlex.join([str(binary), *arguments(server, temporary / "tmux.toml")])
    shell = shlex.join(
        [
            "env",
            "PS1=WINGMAN_TEST_SHELL> ",
            "HISTFILE=/dev/null",
            "HISTSIZE=0",
            "bash",
            "--noediting",
            "--noprofile",
            "--norc",
            "-i",
        ]
    )
    subprocess.run(
        client
        + [
            "-f",
            "/dev/null",
            "new-session",
            "-d",
            "-s",
            "formation",
            "-x",
            "80",
            "-y",
            "24",
            shell,
        ],
        check=True,
    )
    subprocess.run(client + ["set-option", "-g", "status", "off"], check=True)
    subprocess.run(client + ["set-option", "-g", "mouse", "on"], check=True)
    terminal = Terminal("tmux", ["-L", socket, "attach-session", "-t", "formation"])
    try:
        terminal.wait("WINGMAN_TEST_SHELL>")
        terminal.send(command + "\r")
        terminal.wait("10000 Tasks")
        p95 = latency(terminal)
        terminal.click("00000100")
        terminal.wait_wrapped("Task: 019b2a9e-c600-7000-8000-000000000100")
        terminal.send("h")
        terminal.wait("Entry 1 · Created")
        resize(terminal, 160, 48)
        until = time.monotonic() + 5
        captured = ""
        while time.monotonic() < until:
            terminal.pump()
            captured = subprocess.check_output(
                client + ["capture-pane", "-p", "-t", "formation"], text=True
            )
            if len(captured.splitlines()) == 48 and "Entry 1 · Created" in captured:
                break
        assert len(captured.splitlines()) == 48 and "Entry 1 · Created" in captured
        shell_pid = int(
            subprocess.check_output(
                client + ["display-message", "-p", "-t", "formation", "#{pane_pid}"], text=True
            )
        )
        children = subprocess.check_output(["pgrep", "-P", str(shell_pid)], text=True).split()
        assert len(children) == 1, children
        pid = int(children[0])
        tty = subprocess.check_output(
            client + ["display-message", "-p", "-t", "formation", "#{pane_tty}"], text=True
        ).strip()
        suspend(terminal, keyboard=True, pid=pid, tty=tty, foreground=True)
        (directory / "tmux.txt").write_text(captured)
        terminal.send("q")
        terminal.wait("WINGMAN_TEST_SHELL>")
        terminal.send("exit\r")
        terminal.finish()
        return {
            "initial_columns": 80,
            "initial_rows": 24,
            "resized_columns": 160,
            "resized_rows": 48,
            "p95_input_to_paint_ms": p95,
            "mouse_forwarding": True,
            "suspend_and_resume": True,
            "restored": True,
        }
    finally:
        (directory / "tmux-last.txt").write_text(terminal.text)
        (directory / "tmux.ansi").write_text(terminal.output)
        terminal.close()
        subprocess.run(client + ["kill-server"], check=False, capture_output=True)


def exits(binary, server, temporary):
    invalid = temporary / "bad-theme.toml"
    invalid.write_text('[profiles.default.formation]\ntheme="invalid"\n')
    for profile, status in [(invalid, 1), (temporary / "sigterm.toml", 0)]:
        terminal = Terminal(binary, arguments(server, profile))
        try:
            if status == 0:
                terminal.wait("10000 Tasks")
                os.kill(terminal.process.pid, signal.SIGTERM)
            terminal.finish(expected_status=status)
        finally:
            terminal.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--report-directory", type=Path, required=True)
    parser.add_argument("--idle-seconds", type=float, default=30)
    args = parser.parse_args()
    args.report_directory.mkdir(parents=True, exist_ok=True)
    subprocess.run(["node", "tests/prepare.mjs"], cwd=ROOT / "frontend", check=True)
    with (
        FormationFixture(args.report_directory / "fixture") as server,
        tempfile.TemporaryDirectory() as temporary,
    ):
        temporary = Path(temporary)
        server.control(scale_to=10000)
        regular_results = []
        for columns, rows in [(80, 24), (160, 48)]:
            server.control(delay_ms=500, reset_snapshots=True)
            result = regular(
                args.binary.resolve(),
                server,
                temporary,
                args.report_directory,
                columns,
                rows,
                args.idle_seconds,
            )
            regular_results.append(result)
            print(json.dumps(result), flush=True)
        server.control(delay_ms=0, reset_snapshots=True)
        themes = theme_matrix(args.binary.resolve(), server, temporary, args.report_directory)
        server.control(delay_ms=500, reset_snapshots=True)
        tmux_result = tmux(args.binary.resolve(), server, temporary, args.report_directory)
        server.control(delay_ms=0, reset_snapshots=True)
        exits(args.binary.resolve(), server, temporary)
        records = server.records()
        assert all(row["method"] == "GET" for row in records)
        sizes = [row["item_count"] for row in records if "item_count" in row]
        assert max(sizes) <= 100
        captures = [row for row in records if "lane_totals" in row]
        assert all(sum(total for _, total in row["lane_totals"]) == 10000 for row in captures)
        report = {
            "scope": "Installed binary; browser-backed HTTPS fixture; real PTYs and attached tmux",
            "regular": regular_results,
            "themes_and_depths": themes,
            "tmux": tmux_result,
            "max_response_page_size": max(sizes),
            "lane_window_limit": 25,
            "lane_cursor_history_limit": 64,
            "lane_active_and_first_snapshot_windows": 12,
            "project_and_history_page_cache_limit_each": 4,
            "handled_error_and_termination_restore": True,
            "get_only": True,
        }
        (args.report_directory / "qualification.json").write_text(json.dumps(report, indent=2))
    print(f"Formation terminal release: {args.report_directory}")


if __name__ == "__main__":
    main()
