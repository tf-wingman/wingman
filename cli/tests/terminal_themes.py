# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte", "httpx"]
# ///
"""Exercise all six theme choices, 16-color and monochrome terminal output."""

import argparse
import tempfile
import time
from pathlib import Path

from file_store_acceptance import filters
from terminal_driver import Terminal

THEMES = [
    "material-light",
    "material-dark",
    "monokai-light",
    "monokai-dark",
    "solarized-light",
    "solarized-dark",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--base", default="https://127.0.0.1:58412/files-api/api/v1")
    parser.add_argument(
        "--ca-file", type=Path, default=Path("/srv/build/wingman-implementation/web/ca.pem")
    )
    parser.add_argument("--report-directory", type=Path, required=True)
    args = parser.parse_args()
    args.report_directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        profile = Path(temporary) / "clients.toml"
        for theme in THEMES + ["monochrome"]:
            selected_theme = theme if theme != "monochrome" else "material-dark"
            profile.write_text(
                f'[profiles.default.file_store]\ntheme="{selected_theme}"\nmotion=false\n'
            )
            terminal = Terminal(
                args.binary,
                [
                    "--url",
                    args.base,
                    "--ca-file",
                    str(args.ca_file),
                    "--config",
                    str(profile),
                    "--no-mouse",
                ],
                environment={
                    "TERM": "xterm",
                    "COLORTERM": "",
                    "NO_COLOR": "1" if theme == "monochrome" else None,
                },
            )
            try:
                terminal.wait("contract.txt")
                filters(terminal, media_type="image/png")
                terminal.wait("1 files")
                terminal.send("\r")
                terminal.wait("image/png")
                until = time.monotonic() + 0.1
                while time.monotonic() < until:
                    terminal.pump()
                assert "[d Download original]" in terminal.text
                assert "image/png" in terminal.text
                (args.report_directory / f"{theme}.txt").write_text(terminal.text)
                (args.report_directory / f"{theme}.ansi").write_text(terminal.output)
                terminal.quit()
                print(f"PASS {theme} keyboard-only image indicator and original download control")
            finally:
                terminal.close()


if __name__ == "__main__":
    main()
