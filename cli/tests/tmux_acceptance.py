# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Keyboard and mouse input through an isolated, attached tmux server."""

import argparse
import shlex
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from terminal_driver import Terminal


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--base", default="https://127.0.0.1:58412/files-api/api/v1")
    parser.add_argument(
        "--ca-file", type=Path, default=Path("/srv/build/wingman-implementation/web/ca.pem")
    )
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    socket = "wingman-acceptance-" + uuid4().hex
    tmux = ["tmux", "-L", socket]
    command = shlex.join([str(args.binary), "--url", args.base, "--ca-file", str(args.ca_file)])
    subprocess.run(
        tmux + ["new-session", "-d", "-s", "files", "-x", "80", "-y", "24", command], check=True
    )
    subprocess.run(tmux + ["set-option", "-g", "mouse", "on"], check=True)
    terminal = Terminal("tmux", ["-L", socket, "attach-session", "-t", "files"])
    try:
        terminal.wait("contract.txt")
        terminal.send("\x1b[<0;6;5M\x1b[<0;6;5m")
        terminal.wait("SHA-256")
        before = subprocess.check_output(tmux + ["capture-pane", "-p", "-t", "files"], text=True)
        terminal.resize(140, 40)
        until = time.monotonic() + 5
        after = ""
        while time.monotonic() < until:
            terminal.pump()
            after = subprocess.check_output(tmux + ["capture-pane", "-p", "-t", "files"], text=True)
            if "SHA-256" in after and len(after.splitlines()) == 40:
                break
        assert "SHA-256" in before and "SHA-256" in after
        terminal.send("\x1b")
        terminal.wait("Read-only immutable files")
        terminal.send("\x10")
        terminal.wait("Actions · Enter / Esc")
        terminal.send("jj\r")
        terminal.wait("object count")
        terminal.send("q")
        import pexpect

        terminal.process.expect(pexpect.EOF, timeout=5)
        terminal.process.close()
        assert terminal.process.exitstatus == 0
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            "80x24 mouse selection before resize\n"
            + before
            + "\n140x40 same file after resize\n"
            + after
        )
        print("PASS attached tmux keyboard, mouse forwarding, resize, palette and clean exit")
    finally:
        terminal.close()
        subprocess.run(tmux + ["kill-server"], check=False, capture_output=True)


if __name__ == "__main__":
    main()
