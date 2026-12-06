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


@pytest.mark.parametrize("disconnect", [False, True])
def test_stop_control_bypasses_capacity_and_replays_until_confirmed(
    formation_client, project_agents, accepted_task, database, disconnect
):
    from contextlib import ExitStack

    from test_task_stop import command

    client, agents, task = formation_client, project_agents, accepted_task
    path = f"/api/v1/runtime/nodes/{agents.settings.node_id}/connection"
    route = "/api/v1/tasks/" + task["task_id"]
    hub = client.app.state.dispatcher

    def wait_stop(state):
        for _ in range(150):
            detail = client.get(route).json()
            if detail["stop"]["state"] == state:
                return detail
            time.sleep(0.01)
        raise AssertionError(detail)

    with ExitStack() as stack:
        socket = stack.enter_context(client.websocket_connect(path))
        socket.send_json(registration(agents))
        assert socket.receive_json()["type"] == "registered"
        original = socket.receive_json()
        report = {
            "type": "delivery",
            "dispatch_id": task["dispatch_id"],
            "agent_id": str(agents.drone),
            "state": "started",
            "observed_at": datetime.now(UTC).isoformat(),
        }
        socket.send_json(report)
        wait_detail(client, route, "status", "in_progress")
        hub.settings = hub.settings.model_copy(update={"dispatch_concurrency": 0})
        stopped = command(client, task["task_id"], "stops", key="stop")
        assert stopped.status_code == 201 and stopped.json()["stopped_at"] is None
        control = socket.receive_json()
        assert control["type"] == "stop"
        assert control["target_start_dispatch_id"] == original["dispatch_id"]
        if disconnect:
            stack.close()
            with psycopg.connect(database) as connection:
                connection.execute("UPDATE formation.task_stop SET last_sent_at=NULL")
            socket = stack.enter_context(client.websocket_connect(path))
            socket.send_json(registration(agents))
            assert socket.receive_json()["type"] == "registered"
            assert socket.receive_json() == control
        ack = {
            "type": "stopped",
            "stop_id": control["stop_id"],
            "target_start_dispatch_id": original["dispatch_id"],
            "agent_id": str(agents.drone),
            "state": "uncertain",
            "observed_at": datetime.now(UTC).isoformat(),
        }
        socket.send_json(ack)
        assert wait_stop("uncertain")["stop"]["stopped_at"] is None
        held = command(
            client,
            task["task_id"],
            "resumptions",
            key="not-stopped",
            interruption_entry_id=stopped.json()["entry_id"],
        )
        assert held.status_code == 409 and held.json()["code"] == "stop_unconfirmed"
        ack["state"] = "confirmed"
        socket.send_json(ack)
        assert wait_stop("confirmed")["stop"]["stopped_at"] is not None
        assert client.get(route).json()["dispatch_state"] is None
        socket.send_json(report)
        assert client.get(route).json()["status"] == "stopped_by_user"
        hub.settings = hub.settings.model_copy(update={"dispatch_concurrency": 1})
        resumed = command(
            client,
            task["task_id"],
            "resumptions",
            key="resume",
            interruption_entry_id=stopped.json()["entry_id"],
        )
        assert resumed.status_code == 201, resumed.text
        next_turn = socket.receive_json()
        assert next_turn["type"] == "dispatch" and next_turn["operation"] == "resume"
        assert next_turn["dispatch_id"] != original["dispatch_id"]
        assert next_turn["agent_id"] == original["agent_id"]
        assert next_turn["payload"] == original["payload"]
        socket.send_json(ack)  # An old confirmation cannot clear the newly resumed execution.
        with psycopg.connect(database) as connection:
            active = connection.execute("SELECT active_dispatch_id FROM formation.task").fetchone()[
                0
            ]
            assert str(active) == next_turn["dispatch_id"]
            assert connection.execute(
                "SELECT state_id FROM formation.dispatch WHERE id=%s", (task["dispatch_id"],)
            ).fetchone() == (7,)
