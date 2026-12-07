# /// script
# requires-python = ">=3.14"
# dependencies = ["pexpect", "pyte", "httpx"]
# ///
"""Actual-service terminal readers runnable without any Wingman backend package."""

import argparse
import hashlib
import json
import ssl
from pathlib import Path
from types import SimpleNamespace

import httpx
from file_store_acceptance import destination, filters
from formation_live_reader import capture, navigate
from terminal_driver import Terminal


def fill(ui, label, value):
    ui.wait(label)
    for y, row in enumerate(ui.screen.display):
        if label in row:
            x, y = row.index(label) + 1, y + 2
            ui.send(f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m")
            ui.send("\x15" + value)
            return
    raise AssertionError(f"No input labeled {label!r}")


def terminal(binary, observer, fleet, root):
    root.mkdir()
    return Terminal(
        binary,
        [
            "--url",
            observer.url,
            "--ca-file",
            str(fleet.certificate),
            "--config",
            str(root / "profile.toml"),
        ],
        columns=240,
        rows=48,
    )


def hangar(binary, observer, fleet, review):
    root = fleet.root / "hangar-cli"
    ui = terminal(binary, observer, fleet, root)
    try:
        ui.wait("Records")
        navigate(ui, "Connection")
        ui.wait(observer.url)
        capture(ui, root, "endpoint")
        navigate(ui, "Conversations")
        ui.wait("Tester")
        ui.send("/")
        ui.wait("Search stored entries")
        fill(ui, "Search stored entries", "value=3")
        fill(ui, "Task ID", review["task_id"])
        ui.click("[Apply filters]")
        ui.wait_gone("Search stored entries")
        ui.wait("hits")
        ui.click("Tester")
        ui.wait("Matching entries")
        ui.click("Entry 6")
        ui.wait("value=3")
        ui.wait(review["task_id"])
        capture(ui, root, "conversation")
        navigate(ui, "Commander")
        metric = next(
            row
            for row in fleet.main["client"].get("commander").json()["metrics"]
            if row["code"] == "total_tokens_7d"
        )
        assert metric["eligible_count"] == 6, metric
        ui.wait(
            f"{metric['reporting_count']}/{metric['eligible_count']} turns reporting"
        )
        capture(ui, root, "commander")
        ui.quit()
        return {
            "conversation_id": review["workers"]["tester"]["conversation_id"],
            "entry_sequence": 6,
            "task_id": review["task_id"],
            "tokens": metric,
        }
    finally:
        capture(ui, root, "last")
        ui.close()
        if hasattr(observer, "records"):
            (root / "requests.json").write_text(json.dumps(observer.records, indent=2))


def files(binary, observer, fleet):
    root = fleet.root / "file-store-cli"
    ui = terminal(binary, observer, fleet, root)
    downloads = []
    try:
        ui.wait("files")
        navigate(ui, "Connection")
        ui.wait(observer.url)
        capture(ui, root, "endpoint")
        navigate(ui, "Files")
        for value in (1, 2, 3):
            content = f"VALUE={value}\n".encode()
            digest = hashlib.sha256(content).hexdigest()
            filters(ui, hash_prefix=digest)
            ui.wait_gone("Apply filters")
            ui.wait("1 files")
            ui.send("\r")
            ui.wait_wrapped(digest)
            ui.wait(f"VALUE={value}")
            target = root / f"submission-{value}.txt"
            destination(ui, target)
            ui.wait("Verified download saved")
            assert target.read_bytes() == content
            downloads.append({"hash": digest, "bytes": len(content)})
            capture(ui, root, f"submission-{value}")
            ui.send("\x1b")
            ui.wait("[/ Filters]")
        navigate(ui, "Commander")
        ui.wait("Commander · Enter opens matching Files")
        summary = fleet.files.get("commander").json()
        for metric in summary["metrics"]:
            ui.wait(
                f"{metric['code'].replace('_', ' ')}  {metric['value']:.0f} "
                f"{metric['unit']} [{metric['state']}]"
            )
        capture(ui, root, "commander")
        ui.quit()
        return {"downloads": downloads, "commander": summary}
    finally:
        capture(ui, root, "last")
        ui.close()
        if hasattr(observer, "records"):
            (root / "requests.json").write_text(json.dumps(observer.records, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", choices=["hangar", "file_store"], required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca-file", type=Path, required=True)
    parser.add_argument("--report-directory", type=Path, required=True)
    parser.add_argument("--task-id")
    parser.add_argument("--conversation-id")
    args = parser.parse_args()
    if args.service == "hangar" and not (args.task_id and args.conversation_id):
        parser.error("Hangar requires the Task and Tester Conversation IDs")
    root = args.report_directory
    root.mkdir(parents=True, exist_ok=True)
    with httpx.Client(
        base_url=args.url + "/", verify=ssl.create_default_context(cafile=args.ca_file)
    ) as api:
        observer = SimpleNamespace(url=args.url)
        fleet = SimpleNamespace(
            root=root, certificate=args.ca_file, files=api, main={"client": api}
        )
        review = {
            "task_id": args.task_id,
            "workers": {"tester": {"conversation_id": args.conversation_id}},
        }
        result = (
            hangar(args.binary, observer, fleet, review)
            if args.service == "hangar"
            else files(args.binary, observer, fleet)
        )
    result["api_url"] = args.url
    (root / "qualification.json").write_text(json.dumps(result, indent=2))
    print(f"Native {args.service} reader passed: {root}", flush=True)


if __name__ == "__main__":
    main()
