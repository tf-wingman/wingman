# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte"]
# ///
"""Search, immutable transcript windows, Unicode and held-pointer PTY checks."""

import argparse
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

from hangar_read_acceptance import ROOT, FixtureServer, click, coordinates, mouse_quit
from terminal_driver import Terminal


def first_line(terminal):
    matches = re.findall(r"line-\d{4}", terminal.text)
    assert matches, terminal.text
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    arguments = parser.parse_args()
    subprocess.run(["node", "tests/prepare.mjs"], cwd=ROOT / "frontend", check=True)
    with (
        FixtureServer(Path("/srv/build/wingman-implementation/web")) as server,
        tempfile.TemporaryDirectory() as temporary,
    ):
        server.history = True
        terminal = Terminal(
            arguments.binary.resolve(),
            [
                "--url",
                server.base,
                "--ca-file",
                "/srv/build/wingman-implementation/web/ca.pem",
                "--config",
                str(Path(temporary) / "profile.toml"),
            ],
        )
        try:
            terminal.wait("owner@endurance")
            terminal.send("m" + "\x1b[B" * 4 + "\r")
            terminal.wait("Ended reviewer")
            terminal.send("/")
            terminal.wait("Search stored entries")
            terminal.send("Repeated" + "\t" * 8 + "\r")
            terminal.wait("2 hits")
            terminal.send("\r")
            terminal.wait("Matching entries")
            terminal.send("\x1b[B\r")
            terminal.wait("Entry 61")
            terminal.send("\x1b[F")
            terminal.wait("TAIL_OF_LONG_ENTRY")
            assert "UNSAFE_WINDOW_TITLE" not in terminal.output
            anchor = first_line(terminal)
            terminal.resize(160, 48)
            terminal.wait(anchor)
            assert first_line(terminal) == anchor, terminal.text
            terminal.resize(80, 24)
            terminal.wait(anchor)
            assert first_line(terminal) == anchor, terminal.text

            # A head observation preserves the selected entry and text anchor,
            # but invalidates an in-flight press even if its target still exists.
            x, y = coordinates(terminal, "[Older]")
            cursor_reads = sum("cursor=" in path for _, path in server.requests)
            terminal.send(f"\x1b[<0;{x};{y}M")
            server.latest = 121
            terminal.wait("1 new entries", timeout=12)
            assert first_line(terminal) == anchor, terminal.text
            terminal.send(f"\x1b[<0;{x};{y}m")
            deadline = time.monotonic() + 0.3
            while time.monotonic() < deadline:
                terminal.pump()
            assert sum("cursor=" in path for _, path in server.requests) == cursor_reads
            click(terminal, "[l Latest]")
            terminal.wait("Entry 121")
            assert "line-0199" not in terminal.text

            # Search results retain their filters and expose every distinct hit.
            click(terminal, "[Back]")
            terminal.wait("2 hits")
            click(terminal, "Ended reviewer")
            click(terminal, "Entry 60")
            terminal.wait("Ledger <final>.pdf")
            terminal.send("\x1b[F")
            terminal.wait("Repeated stored message.")
            terminal.send("\x1b[5~")
            terminal.wait("Entry 34")
            terminal.send("\x1b[6~")
            terminal.wait("Entry 35")
            server.expired = True
            terminal.send("\x1b[6~")
            terminal.wait("Transcript snapshot expired")
            assert "Entry 35" in terminal.text
            terminal.send("r")
            deadline = time.monotonic() + 10
            while not any("around=35" in path for _, path in server.requests):
                terminal.pump()
                assert time.monotonic() < deadline
            # A refreshed window contains earlier adjacent entries; the expired
            # window started at 35 and could not have selected entry 34.
            terminal.send("[")
            terminal.wait("Entry 34")
            assert "Transcript snapshot expired" not in terminal.text
            mouse_quit(terminal)
        finally:
            terminal.close()
        assert any("around=60" in path for _, path in server.requests)
        assert any("around=61" in path for _, path in server.requests)
        assert any("q=Repeated" in path for _, path in server.requests)
        arguments.report.parent.mkdir(parents=True, exist_ok=True)
        arguments.report.write_text(
            json.dumps(
                {
                    "scope": "HTTPS fixture and real PTY, not native agent execution",
                    "distinct_search_hits": True,
                    "literal_unicode_and_inert_controls": True,
                    "resize_preserves_reader_anchor": True,
                    "incoming_preserves_reader_anchor": True,
                    "held_pointer_invalidated": True,
                    "explicit_latest": True,
                    "older_newer_and_expired_cursor_recovery": True,
                },
                indent=2,
            )
        )
    print(f"Hangar transcript acceptance: {arguments.report}")


if __name__ == "__main__":
    main()
