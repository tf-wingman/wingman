# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte", "httpx"]
# ///
"""Installed-client acceptance against the shared live File Store fixture.

Start frontend/tests/live_file_store.py, then run this with uv run and --binary.
Only the acceptance proxy injects transport faults; the service runs unchanged.
"""

import argparse
import ssl
import tempfile
import time
from pathlib import Path

import httpx
import pexpect
from fault_proxy import FaultProxy
from terminal_driver import Terminal


def filters(terminal, **values):
    terminal.send("/")
    terminal.wait("Apply filters")
    fields = [
        "name",
        "hash_prefix",
        "media_type",
        "availability",
        "stored_from",
        "stored_until",
        "sort",
    ]
    terminal.send("".join("\x15" + values.get(key, "") + "\t" for key in fields) + "\r")


def destination(terminal, target):
    terminal.send("d")
    terminal.wait("Destination filename")
    terminal.send("\x15" + str(target) + "\t\r")


def edit_preview(terminal, value):
    terminal.send("e")
    terminal.wait("Review change")
    terminal.send("\x15" + str(value) + "\t\r")
    terminal.wait("Apply remote change")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--base", default="https://127.0.0.1:58412/files-api/api/v1")
    parser.add_argument(
        "--certificates", type=Path, default=Path("/srv/build/wingman-implementation/web")
    )
    args = parser.parse_args()
    trust = ssl.create_default_context(cafile=str(args.certificates / "ca.pem"))
    with httpx.Client(verify=trust) as api, tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        with FaultProxy(args.base, args.certificates) as proxy:

            def client(mouse=False, columns=80, rows=24):
                return Terminal(
                    args.binary,
                    [
                        "--url",
                        proxy.base,
                        "--ca-file",
                        str(args.certificates / "ca.pem"),
                        "--config",
                        str(directory / "profiles.toml"),
                    ]
                    + ([] if mouse else ["--no-mouse"]),
                    columns=columns,
                    rows=rows,
                )

            terminal = client(mouse=True)
            try:
                terminal.wait("contract.txt")
                filters(terminal, name="contract", sort="-bytes")
                terminal.wait("2 files")
                terminal.send("\r")
                terminal.wait("text excerpt truncated")
                terminal.send("\x1b[F")
                terminal.wait("download contains full original")
                terminal.send("\x1b")
                terminal.wait("2 files")
                target = directory / "contract.txt"
                destination(terminal, target)
                terminal.wait("Verified download saved")
                assert target.read_bytes() == b"Signed agreement.\n" * 6000
                destination(terminal, target)
                terminal.wait("Destination exists")
                assert target.read_bytes() == b"Signed agreement.\n" * 6000
                proxy.corrupt_content = True
                broken = directory / "bad.txt"
                destination(terminal, broken)
                terminal.wait("checksum mismatch")
                assert not broken.exists()
                assert list(directory.iterdir()) == [target]
                proxy.corrupt_content = False
                proxy.chunk_delay = 0.05
                destination(terminal, directory / "interrupted.txt")
                terminal.wait("[x Cancel]")
                terminal.send("m")
                terminal.wait("Commander")
                terminal.resize(160, 48)
                terminal.send("\x1b")
                terminal.click("[x Cancel]")
                terminal.wait("Download cancelled")
                assert not (directory / "interrupted.txt").exists()
                assert list(directory.iterdir()) == [target]
                destination(terminal, directory / "quit.txt")
                terminal.wait("[x Cancel]")
                terminal.send("q")
                terminal.wait("Cancel transfer and quit")
                terminal.send("\r")
                terminal.process.expect(pexpect.EOF, timeout=10)
                terminal.process.close()
                assert terminal.process.exitstatus == 0
                assert not (directory / "quit.txt").exists()
                print(
                    "PASS download integrity, collision, cancellation, responsive resize and quit"
                )
            finally:
                terminal.close()
                proxy.chunk_delay = 0

            terminal = client()
            try:
                terminal.wait("contract.txt")
                terminal.send("mj\r")
                initial_config = api.get(args.base + "/config").json()
                revision = initial_config["revision"]
                terminal.wait(f"Revision {revision}")
                edit_preview(terminal, 32768)
                proxy.drop_next_patch = True
                terminal.send("\r")
                terminal.wait("Outcome unknown")
                assert len(proxy.commands) == 1
                proxy.stale_config = initial_config
                terminal.send("a")
                terminal.wait("Awaiting confirmation")
                terminal.wait("Readback shows revision")
                terminal.wait("Draft preview bytes: 32768")
                proxy.stale_config = None
                terminal.send("a")
                terminal.wait(f"Revision {revision + 1}")
                terminal.wait_gone("Awaiting confirmation")
                assert len(proxy.commands) == 2
                assert proxy.commands[0] == proxy.commands[1], proxy.commands
                assert api.get(args.base + "/config").json()["revision"] == revision + 1
                edit_preview(terminal, 8192)
                current = api.get(args.base + "/config")
                changed = api.patch(
                    args.base + "/config",
                    headers={
                        "If-Match": current.headers["etag"],
                        "Idempotency-Key": "acceptance-conflict-" + str(time.time_ns()),
                    },
                    json={
                        "actor": {"kind": "commander"},
                        "target": current.json()["target"],
                        "changes": {"preview_byte_cap": 4096},
                    },
                )
                changed.raise_for_status()
                terminal.send("\r")
                terminal.wait("Draft retained")
                terminal.wait(f"Revision {revision + 2}")
                terminal.wait("Draft preview bytes: 8192")
                edit_preview(terminal, 8192)
                terminal.send("\r")
                terminal.wait(f"Revision {revision + 3}")
                terminal.send("mj\r")
                totals = api.get(args.base + "/commander").json()
                terminal.wait(str(int(totals["metrics"][0]["value"])))
                terminal.send("jj\r")
                terminal.wait("6 files")
                terminal.quit()
                print("PASS Config conflict, response loss, same-key replay and Commander parity")
            finally:
                terminal.close()

            proxy.wrong_service = True
            terminal = client()
            try:
                terminal.wait("Reconnecting")
                assert "contract.txt" not in terminal.text
                proxy.wrong_service = False
                # The initial connection failure retries after backoff.
                terminal.wait("contract.txt")
                proxy.fail_reads = True
                terminal.send("r")
                terminal.wait("Reconnecting")
                assert "contract.txt" in terminal.text
                proxy.fail_reads = False
                terminal.wait("50 files")
                terminal.quit()
                print("PASS wrong service, outage retention and reconnect")
            finally:
                terminal.close()

            first_profile = directory / "first-use.toml"
            terminal = Terminal(
                args.binary,
                ["--config", str(first_profile), "--no-mouse"],
                environment={"WINGMAN_FILE_STORE_URL": None},
            )
            try:
                terminal.wait("Local Connection")
                terminal.send(proxy.base + "\t" + str(args.certificates / "ca.pem") + "\t\t\t\t\r")
                terminal.wait("Atlantis File Store")
                terminal.send("s")
                terminal.wait("Local connection profile saved")
                assert proxy.base in first_profile.read_text()
                terminal.quit()
            finally:
                terminal.close()
            terminal = Terminal(
                args.binary,
                ["--config", str(first_profile), "--no-mouse"],
                environment={"WINGMAN_FILE_STORE_URL": None},
            )
            try:
                terminal.wait("contract.txt")
                terminal.quit()
                print("PASS first-use connection form and saved profile restart")
            finally:
                terminal.close()

            # Every emitted catalog request remains explicitly bounded.
            catalog_requests = [path for path in proxy.requests if path.startswith("/files?")]
            assert catalog_requests and all("limit=50" in path for path in catalog_requests)
    print("File Store terminal acceptance passed")


if __name__ == "__main__":
    main()
