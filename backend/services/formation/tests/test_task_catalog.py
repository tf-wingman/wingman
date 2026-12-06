"""Task cards retain one shared snapshot while live work moves between board lanes."""

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from test_review_lifecycle import active, create_tested, finish, start
from test_review_lifecycle import workers as workers
from test_task_annotation import annotate
from test_task_replacement import successors as successors


@pytest.fixture
def task_catalog(formation_client, project_agents, hosting_database, workers, successors, database):
    client, agents = formation_client, project_agents
    project = client.post(
        "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "project"}
    )
    assert project.status_code == 201, project.text
    tasks = []
    for index, worker in enumerate([*workers, *successors]):
        response = client.post(
            "/api/v1/tasks",
            headers={"Idempotency-Key": f"card-{index}"},
            json={
                "actor": {"kind": "agent", "id": str(agents.manager)},
                "project_id": str(agents.project_id),
                "creator_id": str(agents.manager),
                "assignee_id": str(worker),
                "tester_id": str(worker) if index in (2, 3) else None,
                "fixer_id": str(worker) if index in (2, 3) else None,
                "related_task_ids": [],
                "payload": {
                    "title": f"Task {index}",
                    "description": "Inspect ledger",
                    "attachments": [],
                },
            },
        )
        assert response.status_code == 201, response.text
        task_id = UUID(response.json()["task_id"])
        tasks.append(task_id)
        if index == 0:
            continue
        frame = active(database, task_id)
        start(client, agents.settings.node_id, frame)
        if index in (2, 3):
            submitted = finish(client, hosting_database, frame, "submitted")
            assert submitted.status_code == 201, submitted.text
            if index == 3:
                tester = active(database, task_id)
                start(client, agents.settings.node_id, tester)
                findings = finish(
                    client,
                    hosting_database,
                    tester,
                    "findings_submitted",
                    links={"evaluated_submission_id": submitted.json()["entry_id"]},
                )
                assert findings.status_code == 201, findings.text
        elif index in (4, 5):
            finished = finish(client, hosting_database, frame, "paused" if index == 4 else "done")
            assert finished.status_code == 201, finished.text
    return SimpleNamespace(
        client=client,
        agents=agents,
        tasks=tasks,
        workers=[*workers, *successors],
        database=database,
    )


def test_cards_freeze_title_status_and_order_while_live_tasks_change(task_catalog):
    data, client = task_catalog, task_catalog.client
    first = client.get("/api/v1/tasks?limit=1")
    assert first.status_code == 200, first.text
    initial = first.json()
    assert initial["items"][0]["id"] == str(data.tasks[-1])
    before = client.get("/api/v1/tasks", params={"snapshot": initial["snapshot"]}).json()["items"]
    assert len(before) == 6 and len({row["id"] for row in before}) == 6
    assert before[1]["status"] == "paused" and before[1]["prior_phase"] == "in_progress"
    started = active(data.database, data.tasks[0])
    start(client, data.agents.settings.node_id, started)
    updated = annotate(
        client,
        data.tasks[1],
        key="rename-scope",
        kind="scope_amendment",
        actor={"kind": "agent", "id": str(data.agents.manager)},
        amendment={"title": "Changed title"},
    )
    assert updated.status_code == 201, updated.text
    collected = list(initial["items"])
    cursor = initial["next_cursor"]
    while cursor:
        response = client.get("/api/v1/tasks", params={"cursor": cursor, "limit": 2})
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["snapshot"] == initial["snapshot"] and page["as_of"] == initial["as_of"]
        collected.extend(page["items"])
        cursor = page["next_cursor"]
    assert collected == before
    current = client.get("/api/v1/tasks").json()["items"]
    assert len(current) == 6 and current != before
    assert (
        next(row for row in current if row["id"] == str(data.tasks[1]))["title"] == "Changed title"
    )
    old_queue = client.get(
        "/api/v1/tasks", params={"snapshot": initial["snapshot"], "lane": "queue"}
    ).json()["items"]
    assert [row["id"] for row in old_queue] == [str(data.tasks[0])]
    assert client.get("/api/v1/tasks?lane=queue").json()["items"] == []
    assert (
        client.get(
            "/api/v1/tasks", params={"cursor": initial["next_cursor"], "lane": "work"}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/tasks", params={"snapshot": str(uuid4())}).status_code == 410
    assert client.get("/api/v1/tasks?cursor=invalid").status_code == 422
    assert client.get("/api/v1/tasks?invented=value").status_code == 422
    assert client.get("/api/v1/tasks?lane=obsolete").status_code == 422
    assert (
        client.get(
            "/api/v1/tasks",
            params={
                "updated_from": "2026-12-06T00:00:00Z",
                "updated_until": "2026-12-05T00:00:00Z",
            },
        ).status_code
        == 422
    )


def test_participant_role_and_node_apply_to_one_assignment_and_not_a_cartesian_join(
    formation_client, project_agents, hosting_database, workers, database
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    common = {"participant_id": str(workers[0]), "node_id": str(agents.settings.node_id)}
    wrong = client.get("/api/v1/tasks", params=common | {"role": "tester"})
    assert wrong.status_code == 200 and wrong.json()["items"] == []
    correct = client.get("/api/v1/tasks", params=common | {"role": "assignee"}).json()["items"]
    assert [row["id"] for row in correct] == [str(task_id)]
    assert (
        client.get(
            "/api/v1/tasks", params=common | {"role": "assignee", "node_id": str(uuid4())}
        ).json()["items"]
        == []
    )
    # Creator is also a concrete assignment for filtering, independent of the three worker roles.
    creator = client.get(
        "/api/v1/tasks", params={"role": "creator", "participant_id": str(agents.manager)}
    ).json()["items"]
    assert len(creator) == 1 and creator[0]["id"] == str(task_id)
    assert len(client.get("/api/v1/tasks").json()["items"]) == 1
