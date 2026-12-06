"""Task acceptance is atomic with immutable assignment, history and its first dispatch."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from wingman_wire.protocol import Dispatch


def task_payload(agents):
    return {
        "actor": {"kind": "agent", "id": str(agents.manager)},
        "project_id": str(agents.project_id),
        "creator_id": str(agents.manager),
        "assignee_id": str(agents.drone),
        "tester_id": None,
        "fixer_id": None,
        "related_task_ids": [],
        "payload": {
            "title": "Reconcile",
            "description": "Review the opening balance.",
            "attachments": [],
        },
    }


def project(client, agents):
    assert (
        client.post(
            "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "project"}
        ).status_code
        == 201
    )


def test_task_retry_commits_one_binding_history_and_dispatch(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    project(client, agents)
    payload = task_payload(agents)
    with ThreadPoolExecutor(max_workers=5) as executor:
        responses = list(
            executor.map(
                lambda _: client.post(
                    "/api/v1/tasks", json=payload, headers={"Idempotency-Key": "direct"}
                ),
                range(5),
            )
        )
    assert all(response.status_code == 201 for response in responses), [
        response.text for response in responses
    ]
    result = responses[0].json()
    assert all(response.json() == result for response in responses)
    assert result["status"] == "created" and result["sequence"] == 1
    detail = client.get("/api/v1/tasks/" + result["task_id"]).json()
    assert detail["original_payload"] == payload["payload"] == detail["effective_payload"]
    assert detail["roles"]["assignee"]["agent"]["id"] == str(agents.drone)
    assert detail["roles"]["tester"] is None and detail["dispatch_state"] == "pending"
    entries = client.get("/api/v1/tasks/" + result["task_id"] + "/history").json()["items"]
    assert len(entries) == 1 and entries[0]["id"] == result["entry_id"]
    assert entries[0]["actor"] == payload["actor"] and entries[0]["payload"] == payload["payload"]
    assert client.get("/api/v1/projects/" + str(agents.project_id)).json()["task_count"] == 1
    with psycopg.connect(database) as connection:
        dispatch = Dispatch.model_validate(
            connection.execute("SELECT body FROM formation.dispatch").fetchone()[0]
        )
        assert str(dispatch.dispatch_id) == result["dispatch_id"]
        assert dispatch.payload.model_dump(mode="json") == payload["payload"]
        assert connection.execute("SELECT count(*) FROM formation.worker_binding").fetchone() == (
            1,
        )
    changed = client.post(
        "/api/v1/tasks",
        json=payload | {"payload": payload["payload"] | {"title": "Other"}},
        headers={"Idempotency-Key": "direct"},
    )
    assert changed.status_code == 409 and changed.json()["code"] == "idempotency_conflict"


def test_two_different_creates_cannot_claim_one_drone(formation_client, project_agents, database):
    client, agents = formation_client, project_agents
    project(client, agents)
    payload = task_payload(agents)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda index: client.post(
                    "/api/v1/tasks", json=payload, headers={"Idempotency-Key": f"direct-{index}"}
                ),
                range(2),
            )
        )
    assert sorted(response.status_code for response in results) == [201, 409]
    with psycopg.connect(database) as connection:
        for table in ["task", "task_entry", "task_role", "worker_binding", "dispatch"]:
            assert connection.execute(f"SELECT count(*) FROM formation.{table}").fetchone() == (1,)


def test_invalid_workers_and_missing_attachments_leave_no_task(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    project(client, agents)
    payload = task_payload(agents)
    for index, changes in enumerate(
        [
            {"assignee_id": str(agents.creator)},
            {"related_task_ids": [str(uuid4())]},
            {
                "payload": payload["payload"]
                | {"attachments": [{"hash": "a" * 64, "filename": "contract.pdf"}]}
            },
        ]
    ):
        response = client.post(
            "/api/v1/tasks", json=payload | changes, headers={"Idempotency-Key": f"invalid-{index}"}
        )
        assert response.status_code in [409, 422, 503], response.text
    with psycopg.connect(database) as connection:
        for table in ["task", "task_entry", "task_role", "worker_binding", "dispatch"]:
            assert connection.execute(f"SELECT count(*) FROM formation.{table}").fetchone() == (0,)


def test_one_drone_can_accept_all_three_roles_without_duplicate_binding(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    project(client, agents)
    payload = task_payload(agents) | {"tester_id": str(agents.drone), "fixer_id": str(agents.drone)}
    response = client.post("/api/v1/tasks", json=payload, headers={"Idempotency-Key": "all-roles"})
    assert response.status_code == 201, response.text
    detail = client.get("/api/v1/tasks/" + response.json()["task_id"]).json()
    assert detail["roles"]["assignee"] == detail["roles"]["tester"] == detail["roles"]["fixer"]
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.worker_binding").fetchone() == (
            1,
        )
        assert connection.execute("SELECT count(*) FROM formation.task_role").fetchone() == (3,)
