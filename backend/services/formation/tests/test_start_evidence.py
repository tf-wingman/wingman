"""Acceptance is not execution, and a duplicate confirmed start never duplicates Task history."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from formation.task.execution import delivery
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Delivery


def report(task, agent_id, state):
    return Delivery(
        type="delivery",
        dispatch_id=UUID(task["dispatch_id"]),
        agent_id=agent_id,
        state=state,
        observed_at=datetime.now(UTC),
        conversation_entry_id=uuid4(),
    )


def apply(client, node_id, update):
    client.portal.call(delivery, client.app.state.database, node_id, update)


def test_only_current_confirmed_start_enters_in_progress(
    formation_client, project_agents, accepted_task
):
    client, agents, task = formation_client, project_agents, accepted_task
    route = "/api/v1/tasks/" + task["task_id"]
    apply(client, agents.settings.node_id, report(task, agents.drone, "accepted"))
    assert client.get(route).json()["status"] == "created"
    apply(client, agents.settings.node_id, report(task, agents.drone, "uncertain"))
    assert client.get(route).json()["status"] == "created"
    apply(client, agents.settings.node_id, report(task, agents.drone, "started"))
    assert client.get(route).json()["status"] == "in_progress"
    for state in ["started", "accepted", "uncertain"]:
        apply(client, agents.settings.node_id, report(task, agents.drone, state))
    detail = client.get(route).json()
    assert (
        detail["status"] == "in_progress"
        and detail["sequence"] == 2
        and detail["dispatch_state"] == "started"
    )
    history = client.get(route + "/history").json()["items"]
    assert [entry["kind"] for entry in history] == ["created", "started"]
    assert history[1]["from_status"] == "created" and history[1]["to_status"] == "in_progress"


def test_wrong_agent_or_node_cannot_start_the_task(formation_client, project_agents, accepted_task):
    client, agents, task = formation_client, project_agents, accepted_task
    for node, agent in [(uuid4(), agents.drone), (agents.settings.node_id, agents.creator)]:
        with pytest.raises(ApiError) as error:
            apply(client, node, report(task, agent, "started"))
        assert error.value.body.code == "dispatch_target_mismatch"
    assert client.get("/api/v1/tasks/" + task["task_id"]).json()["status"] == "created"


def test_later_provider_reference_enriches_start_without_another_transition(
    formation_client, project_agents, accepted_task, database
):
    import psycopg

    client, agents, task = formation_client, project_agents, accepted_task
    first = report(task, agents.drone, "started")
    apply(client, agents.settings.node_id, first)
    apply(
        client,
        agents.settings.node_id,
        first.model_copy(update={"provider_turn_ref": "native-message"}),
    )
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT provider_turn_ref FROM formation.dispatch"
        ).fetchone() == ("native-message",)
    detail = client.get("/api/v1/tasks/" + task["task_id"]).json()
    assert detail["sequence"] == 2 and detail["status"] == "in_progress"
