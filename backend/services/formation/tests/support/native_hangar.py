"""Test-only bootstrap: disconnect once after durable input acceptance, before start reporting."""

import argparse
import sys
from pathlib import Path

from hangar.task_delivery.connection import FormationConnection

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--disconnect-marker", required=True, type=Path)
arguments, remaining = parser.parse_known_args()
original = FormationConnection.report


async def report(self, frame, *, force=False):
    await original(self, frame, force=force)
    if frame.state == "accepted" and not arguments.disconnect_marker.exists():
        arguments.disconnect_marker.write_text(str(frame.dispatch_id))
        await self.socket.close(code=1012, reason="Injected acceptance disconnect")


FormationConnection.report = report
sys.argv = ["wingman-hangar-server", *remaining]

from hangar.app import main  # noqa: E402

main()
