"""The actual ASGI WebSocket sends persisted Task input and accepts matching delivery evidence."""

import time
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest
from starlette.websockets import WebSocketDisconnect


def registration(agents, registration_id=None):
    return {
        "type": "register",
        "node_id": str(agents.settings.node_id),
        "cluster_id": str(agents.settings.cluster_id),
        "protocol_major": 1,
        "registration_id": str(registration_id or uuid4()),
        "part": 0,
        "final": True,
        "instances": [
            {
                "agent_id": str(agents.drone),
                "base_group": "drone",
                "status": "idle",
                "thread_state": "available",
            }
        ],
    }


def wait_detail(client, route, field, value):
    for _ in range(150):
        result = client.get(route).json()
        if result[field] == value:
            return result
        time.sleep(0.01)
    raise AssertionError(result)


def test_websocket_pushes_exact_backlog_and_report_changes_task(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task = formation_client, project_agents, accepted_task
    path = f"/api/v1/runtime/nodes/{agents.settings.node_id}/connection"
    route = "/api/v1/tasks/" + task["task_id"]
    with client.websocket_connect(path) as socket:
        socket.send_json(registration(agents))
        accepted = socket.receive_json()
        assert accepted["type"] == "registered" and accepted["accepted_count"] == 1
        dispatch = socket.receive_json()
        assert dispatch["type"] == "dispatch" and dispatch["dispatch_id"] == task["dispatch_id"]
        with psycopg.connect(database) as connection:
            assert (
                connection.execute("SELECT body FROM formation.dispatch").fetchone()[0] == dispatch
            )
        for state in ["accepted", "started"]:
            socket.send_json(
                {
                    "type": "delivery",
                    "dispatch_id": task["dispatch_id"],
                    "agent_id": str(agents.drone),
                    "state": state,
                    "observed_at": datetime.now(UTC).isoformat(),
                }
            )
            detail = wait_detail(client, route, "dispatch_state", state)
            assert detail["status"] == ("created" if state == "accepted" else "in_progress")
        outcome = {
            "actor": {"kind": "agent", "id": str(agents.drone)},
            "kind": "done",
            "role": "assignee",
            "start_dispatch_id": task["dispatch_id"],
            "conversation_ref": {"conversation_id": str(uuid4()), "entry_id": str(uuid4())},
            "payload": {"comment": "Finished.", "attachments": []},
        }
        response = client.post(
            route + "/entries", json=outcome, headers={"Idempotency-Key": "done"}
        )
        assert response.status_code == 201, response.text
        assert client.get(route).json()["status"] == "done"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT disconnected_at IS NOT NULL FROM formation.runtime_node"
        ).fetchone() == (True,)


def test_new_socket_replaces_previous_generation_and_replays_same_dispatch(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task = formation_client, project_agents, accepted_task
    path = f"/api/v1/runtime/nodes/{agents.settings.node_id}/connection"
    with client.websocket_connect(path) as previous:
        previous.send_json(registration(agents))
        first_registered = previous.receive_json()
        first_dispatch = previous.receive_json()
        with client.websocket_connect(path) as current:
            current.send_json(registration(agents))
            second_registered = current.receive_json()
            assert second_registered["generation"] != first_registered["generation"]
            with pytest.raises(WebSocketDisconnect):
                previous.receive_json()
            with psycopg.connect(database) as connection:
                connection.execute(
                    "UPDATE formation.dispatch SET "
                    "last_sent_at=clock_timestamp()-interval '3 seconds'"
                )
            client.portal.call(client.app.state.dispatcher.wake.set)
            assert current.receive_json() == first_dispatch
    assert client.get("/api/v1/tasks/" + task["task_id"]).json()["status"] == "created"


def test_unknown_node_cannot_open_runtime_connection(formation_client):
    with pytest.raises(WebSocketDisconnect):
        with formation_client.websocket_connect(f"/api/v1/runtime/nodes/{uuid4()}/connection"):
            pass
