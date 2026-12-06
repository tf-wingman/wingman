"""A real PM consumes a WSS notice and explicitly posts progress without a worker turn."""

import json
import os
import time
from uuid import uuid4

import psycopg
import pytest
from native_fleet import NativeFleet

pytestmark = pytest.mark.skipif(
    any(
        os.environ.get(name) != "1"
        for name in ("WINGMAN_TEST_OPENCODE", "WINGMAN_TEST_LLM", "WINGMAN_TEST_NAMESPACES")
    ),
    reason="Enable real coding-tool turns and isolated node namespaces",
)


def test_real_follower_explicit_api_update_does_not_echo_or_take_worker_role(database, tmp_path):
    fleet = NativeFleet(tmp_path, database)
    try:
        fleet.start()
        project_id = uuid4()
        administrator = fleet.spawn(
            fleet.main, "Coordinator", "hangar_administrator", "coordinator"
        )
        manager = fleet.spawn(
            fleet.secondary,
            "Project Manager",
            "project_manager",
            "project_manager",
            project_id=project_id,
        )
        worker = fleet.spawn(fleet.main, "Worker", "backend_developer", "drone")
        project = fleet.formation.post(
            "projects",
            headers={"Idempotency-Key": "project"},
            json={
                "actor": {"kind": "agent", "id": administrator["id"]},
                "project_id": str(project_id),
                "name": "Follower qualification",
                "workspace": str(fleet.project),
                "project_manager_id": manager["id"],
                "resources": [],
            },
        )
        assert project.status_code == 201, project.text
        created = fleet.formation.post(
            "tasks",
            headers={"Idempotency-Key": "task"},
            json={
                "actor": {"kind": "agent", "id": manager["id"]},
                "creator_id": manager["id"],
                "project_id": str(project_id),
                "assignee_id": worker["id"],
                "tester_id": None,
                "fixer_id": None,
                "related_task_ids": [],
                "payload": {
                    "title": "Hold for qualification",
                    "description": "Controlled integration: do not edit files or call any API. "
                    "Return exactly "
                    '{"kind":"paused","payload":{"comment":"Waiting for clarification.",'
                    '"attachments":[]},"links":{}}',
                    "attachments": [],
                },
            },
        )
        assert created.status_code == 201, created.text
        task_id = created.json()["task_id"]
        for _ in range(1200):
            detail = fleet.formation.get(f"tasks/{task_id}").json()
            if detail["status"] == "paused":
                break
            time.sleep(0.1)
        assert detail["status"] == "paused", detail
        following = fleet.formation.put(
            f"tasks/{task_id}/followers/{manager['id']}",
            headers={"Idempotency-Key": "follow"},
            json={"actor": {"kind": "commander"}},
        )
        assert following.status_code == 200, following.text
        marker = "PM checked routing " + uuid4().hex
        update = {
            "actor": {"kind": "agent", "id": manager["id"]},
            "kind": "progress",
            "payload": {"comment": marker, "attachments": []},
        }
        instruction = (
            "Controlled integration qualification. Perform exactly one Task API mutation. "
            f"POST {fleet.formation_url}/tasks/{task_id}/entries with JSON "
            + json.dumps(update)
            + ". Set Content-Type: application/json and Idempotency-Key: follower-progress. "
            f"Use the cluster CA at {fleet.certificate} and require HTTP 201. "
            "Use a shell tool with Python urllib or curl. Do not create a project, document, "
            "task or chat message. Do not resume work or claim a worker role. "
            "After confirming the accepted API entry, reply only FOLLOWER_ACK."
        )
        comment = fleet.formation.post(
            f"tasks/{task_id}/entries",
            headers={"Idempotency-Key": "notice-source"},
            json={
                "actor": {"kind": "commander"},
                "kind": "comment",
                "payload": {"comment": instruction, "attachments": []},
            },
        )
        assert comment.status_code == 201, comment.text
        rows = []
        for _ in range(1800):
            with psycopg.connect(database) as connection:
                rows = connection.execute(
                    "SELECT n.id,n.state_id,t.state_id,e.text,d.resolved_at "
                    "FROM formation.task_notice n "
                    "LEFT JOIN hangar.thread_turn t ON t.request_id=n.id "
                    "LEFT JOIN hangar.conversation_entry e ON e.id=t.output_entry_id "
                    "LEFT JOIN hangar.task_delivery d ON d.dispatch_id=n.id "
                    "WHERE n.task_id=%s ORDER BY n.source_sequence",
                    (task_id,),
                ).fetchall()
            if rows and rows[0][1] == 4 and rows[0][4] is not None:
                break
            time.sleep(0.1)
        assert len(rows) == 1 and rows[0][1:3] == (4, 3), rows
        assert "FOLLOWER_ACK" in rows[0][3] and rows[0][4] is not None
        history = fleet.formation.get(f"tasks/{task_id}/history").json()["items"]
        assert [entry["kind"] for entry in history] == [
            "created",
            "started",
            "paused",
            "comment",
            "progress",
        ]
        assert history[-1]["payload"]["comment"] == marker
        assert history[-1]["actor"]["id"] == manager["id"] and history[-1]["role"] is None
        assert fleet.formation.get(f"tasks/{task_id}").json()["status"] == "paused"
        with psycopg.connect(database) as connection:
            assert connection.execute(
                "SELECT count(*) FROM formation.worker_binding WHERE task_id=%s AND agent_id=%s",
                (task_id, manager["id"]),
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM hangar.task_outcome WHERE dispatch_id=%s", (rows[0][0],)
            ).fetchone() == (0,)
        (tmp_path / "qualification.json").write_text(
            json.dumps(
                {
                    "task_id": task_id,
                    "notice_id": str(rows[0][0]),
                    "status": "paused",
                    "follower_output": rows[0][3],
                    "explicit_progress": marker,
                    "physical_hosts": 1,
                    "isolated_node_hostnames": [node["hostname"] for node in fleet.nodes],
                    "history": [entry["kind"] for entry in history],
                },
                indent=2,
            )
        )
    finally:
        fleet.close()
