"""Run all six clients against one clean deployment of separately installed services."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import psycopg
from formation_live_acceptance import FRONTEND, FormationFleet, RecordedAPI, qualify
from formation_remote_acceptance import qualify_remote
from live_formation import CLIENTS, browser, browser_state, reserve_web_port, start_web
from live_service_reader import files, hangar
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from remote_browser import qualify_remote as qualify_remote_browser
from support.native_review import exercise_review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary-directory", type=Path, required=True)
    parser.add_argument("--service-environments", type=Path, required=True)
    parser.add_argument("--remote-host")
    parser.add_argument("--remote-hangar-binary")
    parser.add_argument("--remote-file-store-binary")
    parser.add_argument("--remote-node")
    parser.add_argument("--remote-browser")
    args = parser.parse_args()
    if args.remote_host and not (
        args.remote_hangar_binary and args.remote_file_store_binary
    ):
        parser.error("Remote checks require both native binary paths")
    if bool(args.remote_node) != bool(args.remote_browser):
        parser.error("Browser qualification requires both Node and browser paths")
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
    fleet, webs, observers, reservations = None, [], [], {}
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
        for service in CLIENTS:
            reservations[service] = reserve_web_port(service, dynamic=True)
        fleet = FormationFleet(root, dsn)
        fleet.web_reservations = reservations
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
        for web in webs:
            web.shutdown()
            web.server_close()
        webs.clear()
        reservations["formation"] = reserve_web_port("formation")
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
        remote = {}
        if args.remote_host:
            for service, observed, binary in [
                ("hangar", observers[1], args.remote_hangar_binary),
                ("file_store", observers[2], args.remote_file_store_binary),
            ]:
                directory = root / ("remote-" + service + "-cli")
                before = len(observed.records)
                remote[service] = qualify_remote(
                    args.remote_host,
                    binary,
                    observed.url,
                    fleet.certificate,
                    review["task_id"],
                    review["project_id"],
                    directory,
                    service=service,
                    conversation_id=review["workers"]["tester"]["conversation_id"],
                )
                records = observed.records[before:]
                assert records and all(
                    row["method"] == "GET" and row["status"] == 200 for row in records
                )
                (directory / "requests.json").write_text(json.dumps(records, indent=2))
        remote_web = {}
        if args.remote_host and args.remote_node:
            for service, api in [
                ("hangar", fleet.main["url"]),
                ("file_store", fleet.file_url),
            ]:
                web = start_web(fleet, service)
                webs.append(web)
                evidence = root / ("remote-" + service + "-web")
                evidence.mkdir()
                state = browser_state(fleet, review, "remote") | {
                    "root": str(evidence),
                    "service": service,
                    "api": api,
                    "node_id": fleet.main["id"],
                    "conversation_id": review["workers"]["tester"]["conversation_id"],
                }
                remote_web[service] = qualify_remote_browser(
                    args.remote_host,
                    args.remote_node,
                    args.remote_browser,
                    state,
                    FRONTEND / "tests/remote_service_live.mjs",
                    service=service,
                    artifacts=(
                        "remote-browser.json",
                        "remote-trace.zip",
                        "remote-view.png",
                    ),
                )
                web.shutdown()
                web.server_close()
                webs.clear()
                reservations[service] = reserve_web_port(service)
        for service in ("formation", "hangar", "file_store"):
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
                    "remote_clients": remote,
                    "remote_webapps": remote_web,
                    "three_webapps": connected,
                    "other_webapps_offline": offline,
                },
                indent=2,
            )
        )
        print(f"All six clean-deployment clients passed: {root}", flush=True)
    finally:
        for reserved in reservations.values():
            reserved.close()
        for index, observer in enumerate(observers):
            (root / f"observed-api-{index}.json").write_text(
                json.dumps(observer.records, indent=2)
            )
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
