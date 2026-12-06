"""A Direct Task closes only on the current worker's explicit API outcome."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from formation.task.execution import delivery
from wingman_wire.protocol import Delivery


def outcome(agents, task, kind="done"):
    return {
        "actor": {"kind": "agent", "id": str(agents.drone)},
        "kind": kind,
        "role": "assignee",
        "start_dispatch_id": task["dispatch_id"],
        "conversation_ref": {"conversation_id": str(uuid4()), "entry_id": str(uuid4())},
        "payload": {"comment": "Opening balance agrees with the ledger.", "attachments": []},
    }


def start(client, agents, task):
    client.portal.call(
        delivery,
        client.app.state.database,
        agents.settings.node_id,
        Delivery(
            type="delivery",
            dispatch_id=UUID(task["dispatch_id"]),
            agent_id=agents.drone,
            state="started",
            observed_at=datetime.now(UTC),
        ),
    )


@pytest.mark.parametrize("kind", ["done", "failed"])
def test_explicit_outcome_and_retry_close_once(
    formation_client, project_agents, accepted_task, kind
):
    client, agents, task = formation_client, project_agents, accepted_task
    start(client, agents, task)
    request = outcome(agents, task, kind)
    route = "/api/v1/tasks/" + task["task_id"]
    headers = {"Idempotency-Key": "native-output"}
    first = client.post(route + "/entries", json=request, headers=headers)
    assert first.status_code == 201, first.text
    replay = client.post(route + "/entries", json=request, headers=headers)
    assert replay.status_code == 201 and replay.json() == first.json()
    detail = client.get(route).json()
    assert detail["status"] == kind and detail["sequence"] == 3 and detail["active_role"] is None
    entries = client.get(route + "/history").json()["items"]
    assert [entry["kind"] for entry in entries] == ["created", "started", kind]
    assert entries[-1]["conversation_ref"] == request["conversation_ref"]
    assert entries[-1]["payload"] == request["payload"] and entries[-1]["actor"] == request["actor"]
    again = client.post(
        route + "/entries", json=request, headers={"Idempotency-Key": "different-key"}
    )
    assert again.status_code == 409


def test_wrong_or_unstarted_execution_cannot_close(formation_client, project_agents, accepted_task):
    client, agents, task = formation_client, project_agents, accepted_task
    request = outcome(agents, task)
    route = "/api/v1/tasks/" + task["task_id"]
    response = client.post(
        route + "/entries", json=request, headers={"Idempotency-Key": "not-started"}
    )
    assert response.status_code == 409 and client.get(route).json()["status"] == "created"
    start(client, agents, task)
    for index, change in enumerate(
        [
            {"actor": {"kind": "agent", "id": str(agents.creator)}},
            {"start_dispatch_id": str(uuid4())},
            {"role": "tester"},
        ]
    ):
        response = client.post(
            route + "/entries", json=request | change, headers={"Idempotency-Key": f"wrong-{index}"}
        )
        assert response.status_code == 409, response.text
    assert client.get(route).json()["status"] == "in_progress"
