"""Real coding-tool turns exchange immutable files across isolated node workspace views."""

import hashlib
import json
import os
import time
from uuid import uuid4

import psycopg
import pytest
from native_fleet import NativeFleet

pytestmark = pytest.mark.skipif(
    any(
        os.environ.get(key) != "1"
        for key in (
            "WINGMAN_TEST_OPENCODE",
            "WINGMAN_TEST_LLM",
            "WINGMAN_TEST_NAMESPACES",
        )
    ),
    reason="Enable installed coding tool, real model turns and Linux node namespaces",
)


def test_two_real_nodes_complete_two_fix_rounds_with_immutable_submissions(database, tmp_path):
    fleet = NativeFleet(tmp_path, database)
    try:
        fleet.start()
        project_id = uuid4()
        administrator = fleet.spawn(
            fleet.main, "Coordinator", "hangar_administrator", "coordinator"
        )
        manager = fleet.spawn(
            fleet.main,
            "Project Manager",
            "project_manager",
            "project_manager",
            project_id=project_id,
        )
        workers = {
            "assignee": fleet.spawn(fleet.main, "Assignee", "backend_developer", "drone"),
            "tester": fleet.spawn(fleet.secondary, "Tester", "qa", "drone"),
            "fixer": fleet.spawn(fleet.main, "Fixer", "bug_squasher", "drone"),
        }
        assert len(set(fleet.threads)) == 5
        project = fleet.formation.post(
            "projects",
            headers={"Idempotency-Key": "project"},
            json={
                "actor": {"kind": "agent", "id": administrator["id"]},
                "project_id": str(project_id),
                "name": "Two-node immutable review proof",
                "workspace": str(fleet.project),
                "project_manager_id": manager["id"],
                "resources": [],
            },
        )
        assert project.status_code == 201, project.text
        description = """This Task is a controlled integration exercise with two correction rounds.
Every turn: use a shell tool to run hostname. Include hostname=<that exact output>
and value=<the candidate's integer> in your final payload.comment.
Assignee: create candidate.txt containing exactly VALUE=1 and one newline. Upload
those exact bytes using the supplied artifact_upload URL and cluster CA, then submit
the immutable {hash,filename} reference with filename candidate.txt.
Tester: read the exact current submitted attachment in local_attachments. If the
handoff contains fix, that correction is the subject; otherwise use submission.
For VALUE less than 3, return findings_submitted asking the Fixer to increment the
value by exactly one. For VALUE=3, return done. Include the evaluated submission ID
supplied for this turn. Do not edit files or fix findings in your Tester role.
Fixer: read the candidate in handoff.submission, increase its value by exactly one,
write candidate.txt, and upload its exact bytes to File Store. Return fix_submitted
with that immutable {hash,filename} reference and the supplied findings entry ID.
Assignee and Fixer only: after confirming each upload, deliberately overwrite your
workspace candidate.txt with MUTATED_WORKSPACE and a newline before returning.
That workspace mutation is part of this exercise: future turns must use the stored
attachment, never a mutable workspace copy. Preserve the uploaded hash in the result.
Use only candidate.txt and the supplied attachment paths. Do not inspect other files.
Do not call Formation to append the final outcome; Hangar records and forwards it.
"""
        created = fleet.formation.post(
            "tasks",
            headers={"Idempotency-Key": "review"},
            json={
                "actor": {"kind": "agent", "id": manager["id"]},
                "creator_id": manager["id"],
                "project_id": str(project_id),
                **{f"{role}_id": worker["id"] for role, worker in workers.items()},
                "payload": {
                    "title": "Exercise two review rounds",
                    "description": description,
                    "attachments": [],
                },
            },
        )
        assert created.status_code == 201, created.text
        task_id = created.json()["task_id"]
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            detail = fleet.formation.get("tasks/" + task_id).json()
            if detail["status"] in ("done", "failed", "blocked", "paused", "cancelled"):
                break
            with psycopg.connect(database) as connection:
                held = connection.execute(
                    "SELECT o.error_code FROM hangar.task_outcome o "
                    "WHERE o.task_id=%s AND o.state_id=3",
                    (task_id,),
                ).fetchall()
            assert not held, held
            time.sleep(0.1)
        assert detail["status"] == "done", detail
        history = fleet.formation.get(f"tasks/{task_id}/history").json()["items"]
        assert [entry["kind"] for entry in history] == [
            "created",
            "started",
            "submitted",
            "started",
            "findings_submitted",
            "started",
            "fix_submitted",
            "started",
            "findings_submitted",
            "started",
            "fix_submitted",
            "started",
            "done",
        ]
        outputs = [entry for entry in history if entry["kind"] in ("submitted", "fix_submitted")]
        for value, entry in enumerate(outputs, 1):
            expected = f"VALUE={value}\n".encode()
            digest = hashlib.sha256(expected).hexdigest()
            assert entry["payload"]["attachments"] == [
                {"hash": digest, "filename": "candidate.txt"}
            ]
            response = fleet.files.get(f"files/{digest}/content")
            assert response.status_code == 200 and response.content == expected
        for entry in history:
            if entry["kind"] not in ("submitted", "findings_submitted", "fix_submitted", "done"):
                continue
            node = fleet.secondary if entry["role"] == "tester" else fleet.main
            assert f"hostname={node['hostname']}" in entry["payload"]["comment"]
        assert (fleet.main["workspace"] / "candidate.txt").read_bytes() == b"MUTATED_WORKSPACE\n"
        assert not (fleet.secondary["workspace"] / "candidate.txt").exists()
        assert not (fleet.project / "candidate.txt").exists()
        with psycopg.connect(database) as connection:
            turns = connection.execute(
                "SELECT d.instance_id,count(*) FROM hangar.thread_turn t "
                "JOIN hangar.task_delivery d ON d.dispatch_id=t.request_id "
                "WHERE d.task_id=%s GROUP BY d.instance_id",
                (task_id,),
            ).fetchall()
            assert {str(agent): count for agent, count in turns} == {
                workers["assignee"]["id"]: 1,
                workers["tester"]["id"]: 3,
                workers["fixer"]["id"]: 2,
            }
            kinds = connection.execute(
                "SELECT k.code,count(*) FROM hangar.conversation_entry e "
                "JOIN hangar.conversation_entry_kind k ON k.id=e.kind_id "
                "WHERE e.task_id=%s GROUP BY k.code",
                (task_id,),
            ).fetchall()
            assert dict(kinds) == {"input": 6, "result": 6}
            assert connection.execute(
                "SELECT count(*) FROM hangar.conversation_entry_in_task_entry x "
                "JOIN hangar.conversation_entry e ON e.id=x.conversation_entry_id "
                "WHERE e.task_id=%s",
                (task_id,),
            ).fetchone() == (6,)
        (tmp_path / "qualification.json").write_text(
            json.dumps(
                {
                    "task_id": task_id,
                    "status": detail["status"],
                    "physical_hosts": 1,
                    "isolated_node_hostnames": [node["hostname"] for node in fleet.nodes],
                    "history": [entry["kind"] for entry in history],
                    "file_hashes": [
                        entry["payload"]["attachments"][0]["hash"] for entry in outputs
                    ],
                },
                indent=2,
            )
        )
    finally:
        fleet.close()
