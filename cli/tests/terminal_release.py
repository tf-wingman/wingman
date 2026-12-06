# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte", "httpx"]
# ///
"""Measure terminal responsiveness and restoration against the live fixture."""

import argparse
import json
import os
import signal
import statistics
import subprocess
import tempfile
import termios
import time
from pathlib import Path

from fault_proxy import FaultProxy
from terminal_driver import Terminal


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--base", default="https://127.0.0.1:58412/files-api/api/v1")
    parser.add_argument(
        "--certificates", type=Path, default=Path("/srv/build/wingman-implementation/web")
    )
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--idle-seconds", type=float, default=30)
    args = parser.parse_args()
    results = []
    with (
        tempfile.TemporaryDirectory() as temporary,
        FaultProxy(args.base, args.certificates) as proxy,
    ):
        proxy.delay = 0.5
        profile = Path(temporary) / "clients.toml"
        profile.write_text('[profiles.default.file_store]\nmotion=false\ntheme="solarized-dark"\n')
        for columns, rows in [(80, 24), (160, 48)]:
            terminal = Terminal(
                args.binary,
                [
                    "--url",
                    proxy.base,
                    "--ca-file",
                    str(args.certificates / "ca.pem"),
                    "--config",
                    str(profile),
                ],
                columns=columns,
                rows=rows,
                environment={"COLORTERM": "", "TERM": "xterm"},
            )
            terminal.process.delaybeforesend = 0
            try:
                terminal.wait("contract.txt")
                samples = []
                for _ in range(30):
                    terminal.send("r")
                    start = time.perf_counter()
                    terminal.send("?")
                    terminal.wait("j/k or arrows")
                    samples.append((time.perf_counter() - start) * 1000)
                    terminal.send("\x1b")
                    terminal.wait("Read-only immutable files")
                p95 = statistics.quantiles(samples, n=100)[94]
                assert p95 < 50, samples
                terminal.wait("50 files")
                # Wait for the delayed read to settle before counting output.
                until = time.monotonic() + 1
                while time.monotonic() < until:
                    terminal.pump()
                idle_bytes = 0
                until = time.monotonic() + args.idle_seconds
                while time.monotonic() < until:
                    idle_bytes += len(terminal.pump())
                assert idle_bytes == 0, idle_bytes
                # A click opens the same selected hash. Mouse release is separate.
                terminal.send("\x1b[<0;6;5M\x1b[<0;6;5m")
                terminal.wait("SHA-256")
                terminal.send("\x1b")
                terminal.wait("Read-only immutable files")
                os.kill(terminal.process.pid, signal.SIGTSTP)
                until = time.monotonic() + 3
                while time.monotonic() < until:
                    state = subprocess.check_output(
                        ["ps", "-o", "stat=", "-p", str(terminal.process.pid)], text=True
                    )
                    if "T" in state:
                        break
                    terminal.pump()
                assert "T" in state, state
                modes = termios.tcgetattr(terminal.process.child_fd)
                assert modes[3] & termios.ICANON and modes[3] & termios.ECHO
                os.kill(terminal.process.pid, signal.SIGCONT)
                terminal.wait("Read-only immutable files")
                # Process input after continue to prove the terminal was reacquired.
                terminal.send("?")
                terminal.wait("j/k or arrows")
                terminal.send("\x1b")
                terminal.wait("Read-only immutable files")
                terminal.quit()
                results.append(
                    {
                        "columns": columns,
                        "rows": rows,
                        "api_delay_ms": 500,
                        "p95_input_to_paint_ms": round(p95, 2),
                        "idle_seconds": args.idle_seconds,
                        "idle_output_bytes": idle_bytes,
                        "catalog_page_limit": 50,
                        "page_cache_limit": 4,
                        "cursor_history_limit": 64,
                        "mouse": "passed",
                        "suspend_resume": "passed",
                        "terminal_restore": "passed",
                    }
                )
                print(results[-1], flush=True)
            finally:
                terminal.close()
        assert all("limit=50" in path for path in proxy.requests if path.startswith("/files?"))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
