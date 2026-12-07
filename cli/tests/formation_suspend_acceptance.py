# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Resume after resize with the asynchronous terminal reader already waiting."""

import argparse
import json
import os
import signal
import subprocess
import tempfile
import termios
import time
from contextlib import ExitStack
from pathlib import Path

from formation_fixture import CERTIFICATES, FormationFixture
from terminal_driver import Terminal


def repaint(terminal, columns, rows):
    terminal.resize(columns, rows)
    until = time.monotonic() + 5
    while time.monotonic() < until:
        terminal.pump()
        footer = terminal.screen.display[-2]
        if "[Quit]" in footer and footer.index("[Quit]") >= columns * 4 // 5 - 2:
            return
    raise AssertionError(f"The resized client did not repaint\n{terminal.text}")


def stop_and_resume(terminal, keyboard):
    if keyboard:
        terminal.send("\x1a")
    else:
        os.kill(terminal.process.pid, signal.SIGTSTP)
    until = time.monotonic() + 5
    status = ""
    while time.monotonic() < until:
        terminal.pump()
        status = subprocess.check_output(
            ["ps", "-o", "stat=", "-p", str(terminal.process.pid)], text=True
        )
        if "T" in status:
            break
    assert "T" in status, status
    modes = termios.tcgetattr(terminal.process.child_fd)
    assert modes[3] & termios.ICANON and modes[3] & termios.ECHO
    os.kill(terminal.process.pid, signal.SIGCONT)
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if "Menu" in terminal.pump():
            break
    else:
        raise AssertionError("Resume did not repaint")
    terminal.send("?")
    terminal.wait("Keys")
    terminal.send("\x1b")
    terminal.wait_gone("Keys")
    terminal.wait("Entry 1 · Created")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--report-directory", type=Path, required=True)
    parser.add_argument("--base")
    parser.add_argument("--ca-file", type=Path, default=CERTIFICATES / "ca.pem")
    args = parser.parse_args()
    root = args.report_directory
    root.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack, tempfile.TemporaryDirectory() as tmp:
        base = args.base or stack.enter_context(FormationFixture(root / "fixture")).base
        for columns, rows in [(80, 24), (160, 48)]:
            terminal = Terminal(
                args.binary.resolve(),
                [
                    "--url",
                    base,
                    "--ca-file",
                    str(args.ca_file),
                    "--config",
                    str(Path(tmp) / "profile.toml"),
                ],
                columns=columns,
                rows=rows,
            )
            terminal.process.delaybeforesend = 0
            try:
                terminal.wait("69 Tasks")
                terminal.send("\r")
                terminal.wait_wrapped("Task: 019b2a9e-c600-7000-8000-000000000100")
                terminal.send("h")
                terminal.wait("Entry 1 · Created")
                repaint(terminal, *((160, 48) if columns == 80 else (80, 24)))
                stop_and_resume(terminal, keyboard=False)
                stop_and_resume(terminal, keyboard=True)
                terminal.quit()
            finally:
                (root / f"{columns}.ansi").write_text(terminal.output)
                (root / f"{columns}.txt").write_text(terminal.text)
                terminal.close()
        (root / "qualification.json").write_text(
            json.dumps(
                {
                    "widths": [80, 160],
                    "external_SIGTSTP": True,
                    "keyboard_Ctrl_Z": True,
                    "raw_modes_restored_while_stopped": True,
                    "resumed_input": True,
                    "history_selection_retained": True,
                },
                indent=2,
            )
        )
    print(f"Formation suspend acceptance: {root}")


if __name__ == "__main__":
    main()
