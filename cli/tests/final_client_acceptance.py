"""Run all six clients against one clean deployment of separately installed services."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import psycopg
from file_store_acceptance import destination, filters
from formation_live_acceptance import FRONTEND, FormationFleet, RecordedAPI, qualify
from formation_live_reader import capture, navigate
from hangar_membership_acceptance import fill
from live_formation import CLIENTS, browser, start_web
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from support.native_review import exercise_review
from terminal_driver import Terminal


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
        navigate(ui, "Conversations")
        ui.wait("Tester")
        ui.send("/")
        ui.wait("Search stored entries")
        fill(ui, "Search stored entries", "value=3")
        fill(ui, "Task ID", review["task_id"])
        ui.click("[Apply filters]")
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
        (root / "requests.json").write_text(json.dumps(observer.records, indent=2))


def files(binary, observer, fleet):
    root = fleet.root / "file-store-cli"
    ui = terminal(binary, observer, fleet, root)
    downloads = []
    try:
        ui.wait("files")
        for value in (1, 2, 3):
            content = f"VALUE={value}\n".encode()
            digest = hashlib.sha256(content).hexdigest()
            filters(ui, hash_prefix=digest)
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
        (root / "requests.json").write_text(json.dumps(observer.records, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary-directory", type=Path, required=True)
    parser.add_argument("--service-environments", type=Path, required=True)
    args = parser.parse_args()
    root = Path(
        tempfile.mkdtemp(
            prefix="final-six-client-", dir="/srv/build/wingman-implementation"
        )
    )
    print(f"Six-client clean-deployment evidence: {root}", flush=True)
    environments = args.service_environments.resolve()
    os.environ["PATH"] = (
        ":".join(
            str(environments / name / "bin")
            for name in ("hangar", "formation", "file_store")
        )
        + ":"
        + os.environ["PATH"]
    )
    executables = {}
    for name in ("hangar", "formation", "file_store"):
        executable = shutil.which("wingman-" + name.replace("_", "-") + "-server")
        assert executable and executable.startswith(str(environments / name)), (
            executable
        )
        executables[name] = executable
    for name, (_, prefix) in CLIENTS.items():
        subprocess.run(
            [
                "npm",
                "run",
                "build",
                "--workspace",
                "@wingman/" + name.replace("_", "-") + "-web",
                "--",
                "--base=" + prefix,
            ],
            cwd=FRONTEND,
            check=True,
        )
    server = os.environ["WINGMAN_TEST_DATABASE_URL"]
    name = "wingman_final_clients_" + uuid4().hex
    dsn = make_conninfo(**(conninfo_to_dict(server) | {"dbname": name}))
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    fleet, webs, observers = None, [], []
    try:
        subprocess.run(
            [
                str(environments / "database/bin/wingman-db"),
                "--dsn-env",
                "WINGMAN_FINAL_DSN",
                "migrate",
            ],
            env=os.environ | {"WINGMAN_FINAL_DSN": dsn},
            check=True,
        )
        fleet = FormationFleet(root, dsn)
        fleet.start()
        review_root = root / "review"
        review_root.mkdir()
        review = exercise_review(fleet, dsn, review_root)
        print(f"Fresh-wheel two-round Task Done: {review['task_id']}", flush=True)
        binaries = args.binary_directory.resolve()
        observer = RecordedAPI(fleet)
        observers.append(observer)
        formation = qualify(
            binaries / "wingman-formation",
            fleet,
            review,
            observer,
            lambda: webs.append(start_web(fleet, "formation")),
        )
        observer = RecordedAPI(fleet, fleet.main["url"])
        observers.append(observer)
        hangar_result = hangar(binaries / "wingman-hangar", observer, fleet, review)
        observer = RecordedAPI(fleet, fleet.file_url)
        observers.append(observer)
        file_result = files(binaries / "wingman-file-store", observer, fleet)
        assert all(
            row["method"] == "GET" and row["status"] == 200
            for item in observers[1:]
            for row in item.records
        )
        for service in ("hangar", "file_store"):
            webs.append(start_web(fleet, service))
        connected = browser(fleet, review, "connected")
        for web in webs[1:]:
            web.shutdown()
            web.server_close()
        del webs[1:]
        offline = browser(fleet, review, "offline")
        (root / "qualification.json").write_text(
            json.dumps(
                {
                    "scope": "Three separately installed service wheels, six clients, one clean database; two Hangar namespaces on one physical host",
                    "service_executables": executables,
                    "installation": json.loads(
                        (environments / "installation.json").read_text()
                    ),
                    "formation_cli_and_web": formation,
                    "hangar_cli": hangar_result,
                    "file_store_cli": file_result,
                    "three_webapps": connected,
                    "other_webapps_offline": offline,
                },
                indent=2,
            )
        )
        print(f"All six clean-deployment clients passed: {root}", flush=True)
    finally:
        for observer in observers:
            observer.close()
        for web in webs:
            web.shutdown()
            web.server_close()
        try:
            if fleet:
                fleet.close()
        finally:
            with psycopg.connect(server, autocommit=True) as connection:
                connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                        sql.Identifier(name)
                    )
                )


if __name__ == "__main__":
    main()
