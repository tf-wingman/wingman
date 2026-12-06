"""Stops hold every role; only the current stop's fixed cutoff may cancel the Task."""

from datetime import datetime, timedelta
from uuid import UUID

import psycopg
import pytest
from formation.task.stopping import expire
from test_review_lifecycle import active, finish, start


def command(client, task_id, route, *, key, actor=None, reason="Stop current work", **extra):
    return client.post(
        f"/api/v1/tasks/{task_id}/{route}",
        headers={"Idempotency-Key": key},
        json={"actor": actor or {"kind": "commander"}, "reason": reason, **extra},
    )


def test_duplicate_stop_preserves_phase_cutoff_and_resumes_only_a_new_start(
    formation_client, project_agents, accepted_task, database
):
    client, task_id = formation_client, accepted_task["task_id"]
    initial = active(database, UUID(task_id))
    first = command(client, task_id, "stops", key="stop")
    assert first.status_code == 201, first.text
    stopped = first.json()
    assert stopped["status"] == "stopped_by_user" and stopped["prior_phase"] == "created"
    assert stopped["stopped_at"] is not None
    requested, cutoff = [
        datetime.fromisoformat(stopped[key]) for key in ("requested_at", "cutoff_at")
    ]
    assert cutoff - requested == timedelta(hours=12)
    for key in ("stop", "another-stop"):
        duplicate = command(client, task_id, "stops", key=key)
        assert duplicate.json() == stopped
    altered = command(client, task_id, "stops", key="stop", reason="Different command")
    assert altered.status_code == 409 and altered.json()["code"] == "idempotency_conflict"
    start(client, project_agents.settings.node_id, initial)
    detail = client.get(f"/api/v1/tasks/{task_id}").json()
    assert detail["status"] == "stopped_by_user" and detail["stop"]["state"] == "confirmed"
    assert len(client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]) == 2
    resumed = command(
        client, task_id, "resumptions", key="resume", interruption_entry_id=stopped["entry_id"]
    )
    assert resumed.status_code == 201 and resumed.json()["status"] == "created", resumed.text
    successor = active(database, UUID(task_id))
    assert successor.dispatch_id != initial.dispatch_id and successor.operation == "start"
    assert successor.agent_id == initial.agent_id and successor.payload == initial.payload
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT state_id FROM formation.dispatch WHERE id=%s", (initial.dispatch_id,)
        ).fetchone() == (7,)
    stale = command(
        client, task_id, "resumptions", key="stale", interruption_entry_id=stopped["entry_id"]
    )
    assert stale.status_code == 409


def test_only_the_current_stop_cutoff_cancels_and_request_metadata_cannot_change(
    formation_client, accepted_task, database
):
    client, task_id = formation_client, accepted_task["task_id"]
    first = command(client, task_id, "stops", key="first").json()
    assert (
        command(
            client,
            task_id,
            "resumptions",
            key="resume-first",
            interruption_entry_id=first["entry_id"],
        ).status_code
        == 201
    )
    second = command(client, task_id, "stops", key="second").json()
    first_cutoff, second_cutoff = [
        datetime.fromisoformat(row["cutoff_at"]) for row in (first, second)
    ]
    assert first_cutoff < second_cutoff
    for sql in (
        "UPDATE formation.task_stop SET cutoff_at=cutoff_at+interval '1 hour'",
        "UPDATE formation.task_stop SET prior_status_id=2",
    ):
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(sql)
    db = client.app.state.database
    assert client.portal.call(lambda: expire(db, at=first_cutoff)) == []
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "stopped_by_user"
    assert client.portal.call(lambda: expire(db, at=second_cutoff)) == [UUID(task_id)]
    assert client.portal.call(lambda: expire(db, at=second_cutoff)) == []
    history = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert [entry["kind"] for entry in history] == [
        "created",
        "stopped",
        "resumed",
        "stopped",
        "cancelled",
    ]
    assert history[-1]["links"] == {"interruption_entry_id": second["entry_id"]}
    closed = command(
        client, task_id, "resumptions", key="too-late", interruption_entry_id=second["entry_id"]
    )
    assert closed.status_code == 409


def test_a_running_worker_requires_stop_confirmation_before_resumption(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    initial = active(database, UUID(task_id))
    start(client, agents.settings.node_id, initial)
    stopped = command(
        client, task_id, "stops", key="stop", actor={"kind": "agent", "id": str(agents.manager)}
    ).json()
    assert stopped["stopped_at"] is None and stopped["prior_phase"] == "in_progress"
    held = command(
        client, task_id, "resumptions", key="held", interruption_entry_id=stopped["entry_id"]
    )
    assert held.status_code == 409 and held.json()["code"] == "stop_unconfirmed"
    late = finish(client, hosting_database, initial, "done")
    assert late.status_code == 409
    cutoff = datetime.fromisoformat(stopped["cutoff_at"])
    assert client.portal.call(lambda: expire(client.app.state.database, at=cutoff)) == [
        UUID(task_id)
    ]
    with psycopg.connect(database) as connection:
        state, frame = connection.execute(
            "SELECT state_id,body FROM formation.task_stop"
        ).fetchone()
    assert state == 1 and frame["target_start_dispatch_id"] == str(initial.dispatch_id)
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "cancelled"


def test_releasing_a_task_wide_stop_preserves_an_existing_agent_pause(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    initial = active(database, UUID(task_id))
    start(client, agents.settings.node_id, initial)
    paused = finish(client, hosting_database, initial, "paused").json()
    stopped = command(client, task_id, "stops", key="stop").json()
    assert stopped["prior_phase"] == "paused" and stopped["stopped_at"] is not None
    released = command(
        client, task_id, "resumptions", key="release", interruption_entry_id=stopped["entry_id"]
    )
    assert released.status_code == 201 and released.json()["status"] == "paused", released.text
    assert released.json()["dispatch_id"] is None
    detail = client.get(f"/api/v1/tasks/{task_id}").json()
    assert detail["pause"]["entry_id"] == paused["entry_id"]
    assert detail["pause"]["reason"] == "paused output" and detail["stop"] is None
    resumed = command(
        client,
        task_id,
        "resumptions",
        key="continue-worker",
        interruption_entry_id=paused["entry_id"],
    )
    assert resumed.status_code == 201 and resumed.json()["dispatch_id"] is not None
