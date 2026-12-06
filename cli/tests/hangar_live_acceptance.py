"""Installed terminal client against real SSH/host namespaces on one physical machine.

Run from the repository with the backend workspace and pexpect/pyte available.
All databases, namespaces, threads, profiles and services belong to this run.
"""

import argparse
import getpass
import json
import os
import shlex
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import psycopg
from hangar_catalog_acceptance import Journey, wait_absent
from hangar_membership_acceptance import activate, fill
from hangar_read_acceptance import ROOT, click
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from terminal_driver import Terminal
from wingman_db.migrate import migrate

sys.path.insert(0, str(ROOT / "backend/services/formation/tests"))
sys.path.insert(0, str(ROOT / "frontend/tests"))
from live_hangar import lose_worker_thread
from native_fleet import NativeFleet


def poll(read, predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = read()
        if predicate(value):
            return value
        time.sleep(0.1)
    raise AssertionError(value)


def snapshot(terminal, root, name):
    (root / f"{name}.txt").write_text(terminal.text)
    (root / f"{name}.ansi").write_text(terminal.output)


def navigate(terminal, section):
    click(terminal, "[Menu]")
    click(terminal, section)


def membership(terminal, fleet):
    terminal.wait(getpass.getuser() + "@127.0.0.1")
    terminal.send("a")
    terminal.wait("SSH hostname")
    values = [
        getpass.getuser(),
        "127.0.0.1",
        str(fleet.secondary["ssh_port"]),
        "fleet",
        fleet.secondary["url"],
    ]
    terminal.send("\t".join(values[:2]) + "\t\x15" + "\t".join(values[2:]) + "\t\r")
    terminal.wait("SHA256:", timeout=30)
    snapshot(terminal, fleet.root, "ssh-fingerprint")
    activate(terminal, 4)
    terminal.wait("Installed identity:", timeout=30)
    terminal.wait(fleet.secondary["hostname"])
    activate(terminal, 4)
    terminal.wait("Membership updated", timeout=30)
    nodes = fleet.main["client"].get("nodes").json()
    assert {row["id"] for row in nodes["items"]} == {node["id"] for node in fleet.nodes}
    assert nodes["membership_revision"] == 2
    snapshot(terminal, fleet.root, "admitted-nodes")
    return {
        "revision": nodes["membership_revision"],
        "secondary_id": fleet.secondary["id"],
    }


def catalog(terminal, fleet):
    peer = fleet.main["client"]
    template = next(
        row
        for row in peer.get("templates").json()["items"]
        if row["code"] == "backend_developer"
    )
    source = peer.get("harnesses/" + template["recommended_profile"]["id"]).json()
    result = {}
    for collection, definition in [
        ("harnesses", source),
        (
            "groups",
            next(
                row
                for row in peer.get("groups").json()["items"]
                if row["base_group"] == "drone"
            ),
        ),
    ]:
        navigate(terminal, collection.title())
        click(terminal, definition["name"])
        click(terminal, "[c Clone]")
        terminal.wait("[Review changes]")
        controls = Journey(terminal, False, collection)
        name = "Terminal " + collection + " copy"
        controls.name(name)
        if collection == "harnesses":
            controls.custom("Default model", 4, "openai/gpt-6.1-sol")
            controls.custom("Reasoning effort", 5, "low")
        snapshot(terminal, fleet.root, "clone-fields-" + collection)
        (fleet.root / ("catalog-source-" + collection + ".json")).write_text(
            json.dumps(peer.get(f"{collection}/{definition['id']}").json(), indent=2)
        )
        controls.review()
        controls.save()
        wait_absent(terminal, "Review · j/k scroll")
        terminal.wait("Saved custom definition " + name)
        created = next(
            row for row in peer.get(collection).json()["items"] if row["name"] == name
        )
        click(terminal, "[e Edit]")
        terminal.wait("[Review changes]")
        description = "Native terminal qualification; future bindings only."
        controls.text("Description", 1, description)
        controls.review()
        controls.save()
        wait_absent(terminal, "Review · j/k scroll")
        terminal.wait("Saved custom definition " + name)
        updated = peer.get(f"{collection}/{created['id']}").json()
        assert updated["revision"] == 2 and updated["description"] == description
        assert (
            peer.get(f"{collection}/{definition['id']}").json()["revision"]
            == definition["revision"]
        )
        if collection == "groups":
            click(terminal, "[d Remove]")
            click(terminal, "[Remove definition]")
            terminal.wait("Custom definition retired")
            assert peer.get(f"groups/{created['id']}").json()["retired_at"]
        result[collection] = created["id"]
        snapshot(terminal, fleet.root, "catalog-" + collection)
    return result


def work(fleet, harness_id, creator):
    coordinator = fleet.spawn(
        fleet.secondary,
        "Terminal Secondary Coordinator",
        "hangar_administrator",
        "coordinator",
    )
    project_id = uuid4()
    manager = fleet.spawn(
        fleet.main,
        "Terminal Project Manager",
        "project_manager",
        "project_manager",
        project_id=project_id,
    )
    project = fleet.formation.post(
        "projects",
        headers={"Idempotency-Key": "terminal-project"},
        json={
            "actor": {"kind": "agent", "id": creator["id"]},
            "project_id": str(project_id),
            "name": "Hangar terminal qualification",
            "workspace": str(fleet.project),
            "project_manager_id": manager["id"],
            "resources": [],
        },
    )
    assert project.status_code == 201, project.text
    peer = fleet.main["client"]
    template = next(
        row
        for row in peer.get("templates").json()["items"]
        if row["code"] == "backend_developer"
    )
    group = next(
        row
        for row in peer.get("groups").json()["items"]
        if row["base_group"] == "drone" and row["origin"] == "built_in"
    )
    response = peer.post(
        "instances",
        headers={"Idempotency-Key": "terminal-worker"},
        json={
            "actor": {"kind": "commander"},
            "node_id": fleet.secondary["id"],
            "label": "Terminal OpenCode worker",
            "group_id": group["id"],
            "template_id": template["id"],
            "harness_id": harness_id,
            "workspace": str(fleet.project),
            "model": "openai/gpt-6.1-terra",
            "effort": "low",
        },
    )
    assert response.status_code in (201, 202), response.text
    worker = poll(
        lambda: peer.get("instances/" + response.json()["id"]).json(),
        lambda row: row["status"] == "idle",
        60,
    )
    fleet.threads.append(worker["thread_ref"])
    marker = "TERMINAL_NATIVE_ACCEPTED"
    created = fleet.formation.post(
        "tasks",
        headers={"Idempotency-Key": marker},
        json={
            "actor": {"kind": "agent", "id": manager["id"]},
            "creator_id": manager["id"],
            "project_id": str(project_id),
            "assignee_id": worker["id"],
            "tester_id": None,
            "fixer_id": None,
            "related_task_ids": [],
            "payload": {
                "title": marker,
                "description": (
                    "Use a shell tool to run this exact installed-Python command: "
                    + shlex.quote(sys.executable)
                    + " -c 'import socket; print(socket.gethostname())'. Do not read or change any files. "
                    "Return a successful task outcome with comment containing "
                    + marker
                    + " and the exact hostname output."
                ),
                "attachments": [],
            },
        },
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["task_id"]
    detail = poll(
        lambda: fleet.formation.get("tasks/" + task_id).json(),
        lambda row: row["status"] in ("done", "failed", "blocked", "paused"),
        240,
    )
    history = fleet.formation.get(f"tasks/{task_id}/history").json()["items"]
    assert detail["status"] == "done", (detail, history)
    assert (
        marker in history[-1]["payload"]["comment"]
        and fleet.secondary["hostname"] in history[-1]["payload"]["comment"]
    )
    entries = peer.get(f"conversations/{worker['conversation_id']}/entries").json()
    (fleet.root / "native-task.json").write_text(
        json.dumps({"task": detail, "history": history, "entries": entries}, indent=2)
    )
    print("Real OpenCode Task completed: " + task_id, flush=True)
    return {
        "task_id": task_id,
        "marker": marker,
        "worker": worker,
        "coordinator": coordinator,
    }


def inspect(terminal, fleet, catalog_ids, task):
    peer = fleet.main["client"]
    navigate(terminal, "Conversations")
    terminal.wait(task["worker"]["label"])
    terminal.send("/")
    terminal.wait("Search stored entries")
    fill(terminal, "Search stored entries", task["marker"])
    fill(terminal, "Task ID", task["task_id"])
    click(terminal, "[Apply filters]")
    terminal.wait("hits")
    click(terminal, task["worker"]["label"])
    terminal.wait("Matching entries")
    click(terminal, "Entry 1")
    terminal.wait(task["task_id"])
    terminal.send("\x1b[F")
    terminal.wait(task["marker"])
    terminal.send("]")
    terminal.wait(fleet.secondary["hostname"])
    snapshot(terminal, fleet.root, "native-conversation")
    navigate(terminal, "Harnesses")
    click(terminal, "Terminal harnesses copy")
    click(terminal, "[e Edit]")
    terminal.wait("[Review changes]")
    controls = Journey(terminal, False, "harnesses")
    controls.text(
        "Description", 1, "Changed after binding; live worker keeps revision two."
    )
    controls.review()
    controls.save()
    wait_absent(terminal, "Review · j/k scroll")
    terminal.wait("Saved custom definition Terminal harnesses copy")
    assert peer.get("harnesses/" + catalog_ids["harnesses"]).json()["revision"] == 3
    assert (
        peer.get("instances/" + task["worker"]["id"]).json()["bound_revisions"][
            "harness"
        ]
        == 2
    )
    navigate(terminal, "Config")
    terminal.wait("Heartbeat interval")
    terminal.send("t")
    terminal.wait("Choose the exact target node")
    nodes = peer.get("nodes").json()["items"]
    index = next(i for i, row in enumerate(nodes) if row["id"] == fleet.secondary["id"])
    terminal.send("\x1b[H" + "\x1b[B" * index + "\r")
    terminal.wait(fleet.secondary["id"])
    click(terminal, "Heartbeat interval")
    terminal.wait("[Keep value]")
    terminal.send("\x153\t\r")
    wait_absent(terminal, "[Keep value]")
    terminal.send("v")
    terminal.wait("Review target and changed keys")
    terminal.send("a")
    terminal.wait("Config applied and read back", timeout=30)
    config = (
        fleet.secondary["client"]
        .get("config", params={"node_id": fleet.secondary["id"]})
        .json()
    )
    assert (
        next(row for row in config["settings"] if row["key"] == "heartbeat_interval")[
            "effective"
        ]
        == 3
    )
    snapshot(terminal, fleet.root, "targeted-config")
    summary = peer.get("commander").json()
    total = next(row for row in summary["metrics"] if row["code"] == "total_tokens_7d")
    assert total["eligible_count"] >= 1
    navigate(terminal, "Commander")
    terminal.wait(
        "Reported tokens · 7 days: "
        + ("Unknown" if total["value"] is None else f"{int(total['value']):,}")
    )
    terminal.wait(
        f"{total['reporting_count']}/{total['eligible_count']} turns reporting"
    )
    snapshot(terminal, fleet.root, "native-commander")
    click(terminal, "Registered agents:")
    terminal.wait(task["worker"]["label"])
    return {
        "config_revision": config["revision"],
        "total": total,
        "bound_harness_revision": 2,
    }


def retire(terminal, fleet, task):
    ended = lose_worker_thread(fleet, task["worker"])
    assert ended["status"] == "ended"
    navigate(terminal, "Nodes")
    terminal.send("r")
    terminal.wait("Records · focused")
    nodes = fleet.main["client"].get("nodes").json()["items"]
    index = next(i for i, row in enumerate(nodes) if row["id"] == fleet.secondary["id"])
    terminal.send("\x1b[H" + "\x1b[B" * index + "\r")
    terminal.wait(fleet.secondary["id"])
    terminal.send("d")
    terminal.wait("[Remove membership]", timeout=30)
    terminal.wait(task["coordinator"]["label"])
    snapshot(terminal, fleet.root, "retirement-review")
    click(terminal, "[Remove membership]")
    terminal.wait("Membership updated", timeout=30)
    retired = fleet.main["client"].get("nodes/" + fleet.secondary["id"]).json()
    assert retired["retired_at"]
    assert (
        fleet.main["client"]
        .get("instances/" + task["coordinator"]["id"])
        .json()["status"]
        == "ended"
    )
    navigate(terminal, "Instances")
    terminal.send("/")
    terminal.wait("Node ID")
    fill(terminal, "Node ID", fleet.secondary["id"])
    click(terminal, "[Apply filters]")
    terminal.wait(task["worker"]["label"])
    click(terminal, task["worker"]["label"])
    terminal.wait("thread_lost")
    terminal.send("c")
    terminal.wait("Thread")
    terminal.send("[")
    terminal.wait(task["marker"])
    snapshot(terminal, fleet.root, "retired-conversation")
    return {
        "retired_node_id": retired["id"],
        "retired_coordinator_id": task["coordinator"]["id"],
        "history_retained": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    options = parser.parse_args()
    server = os.environ["WINGMAN_TEST_DATABASE_URL"]
    root = Path(
        tempfile.mkdtemp(
            prefix="hangar-cli-live-", dir="/srv/build/wingman-implementation"
        )
    )
    name = "wingman_hangar_cli_" + uuid4().hex
    database = make_conninfo(**(conninfo_to_dict(server) | {"dbname": name}))
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    fleet, terminal = None, None
    try:
        migrate(database)
        fleet = NativeFleet(root, database)
        fleet.start(join_secondary=False)
        terminal = Terminal(
            options.binary.resolve(),
            [
                "--url",
                fleet.main["url"],
                "--ca-file",
                str(fleet.certificate),
                "--config",
                str(root / "clients.toml"),
            ],
        )
        admitted = membership(terminal, fleet)
        terminal.resize(160, 48)
        terminal.wait("[Quit]")
        creator = fleet.spawn(
            fleet.main, "Terminal Coordinator", "hangar_administrator", "coordinator"
        )
        catalogs = catalog(terminal, fleet)
        task = work(fleet, catalogs["harnesses"], creator)
        inspection = inspect(terminal, fleet, catalogs, task)
        retirement = retire(terminal, fleet, task)
        terminal.quit()
        (root / "qualification.json").write_text(
            json.dumps(
                {
                    "scope": "installed CLI, real TLS and SSH/host/workspace namespaces on one physical machine",
                    "binary": str(options.binary.resolve()),
                    "membership": admitted,
                    "catalog": catalogs,
                    "task": task,
                    "inspection": inspection,
                    "retirement": retirement,
                },
                indent=2,
            )
        )
        print("Hangar installed CLI live qualification: " + str(root), flush=True)
    finally:
        if terminal:
            snapshot(terminal, root, "last-terminal")
            terminal.close()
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
