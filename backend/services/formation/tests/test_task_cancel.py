"""Commander cancellation ends every phase without replacing its roles or losing stop control."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
import pytest
from formation.task.stopping import expire
from test_review_lifecycle import active, create_tested, finish, start
from test_review_lifecycle import workers as workers
from test_task_stop import command


@pytest.mark.parametrize(
    "phase",
    [
        "created",
        "in_progress",
        "submitted",
        "testing",
        "findings_submitted",
        "fixing",
        "fix_submitted",
        "paused",
        "stopped_by_user",
    ],
)
def test_cancellation_is_terminal_from_every_nonterminal_phase(
    formation_client, project_agents, hosting_database, workers, database, phase
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    route = f"/api/v1/tasks/{task_id}"
    for _ in range(10):
        current = client.get(route).json()
        if current["status"] == phase:
            break
        frame = active(database, task_id)
        if current["status"] == "in_progress" and phase == "paused":
            assert finish(client, hosting_database, frame, "paused").status_code == 201
        elif current["status"] == "in_progress" and phase == "stopped_by_user":
            assert command(client, task_id, "stops", key="stop").status_code == 201
        elif current["status"] in ("created", "submitted", "findings_submitted", "fix_submitted"):
            start(client, agents.settings.node_id, frame)
        else:
            kind = {
                "assignee": "submitted",
                "tester": "findings_submitted",
                "fixer": "fix_submitted",
            }[frame.role]
            links = {}
            if frame.role == "tester":
                subject = frame.handoff.fix or frame.handoff.submission
                links = {"evaluated_submission_id": str(subject.id)}
            elif frame.role == "fixer":
                links = {"findings_entry_id": str(frame.handoff.findings.id)}
            assert finish(client, hosting_database, frame, kind, links=links).status_code == 201
    assert current["status"] == phase
    refused = command(
        client,
        task_id,
        "cancellations",
        key="agent-cancel",
        actor={"kind": "agent", "id": str(agents.manager)},
    )
    assert refused.status_code == 422
    response = command(client, task_id, "cancellations", key="cancel", reason="Cancel this work")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "cancelled" and body["cutoff_at"] is None
    replay = command(client, task_id, "cancellations", key="cancel", reason="Cancel this work")
    assert replay.json() == body
    after = client.get(route).json()
    assert after["status"] == "cancelled" and after["roles"] == current["roles"]
    assert after["original_payload"] == current["original_payload"]
    history = client.get(route + "/history").json()["items"]
    assert history[-1]["kind"] == "cancelled"
    assert (
        history[-1]["from_status"] == phase
        and history[-1]["payload"]["comment"] == "Cancel this work"
    )
    assert sum(entry["kind"] == "cancelled" for entry in history) == 1
    if phase != "stopped_by_user":
        assert all(entry["kind"] != "stopped" for entry in history)
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT active_dispatch_id FROM formation.task WHERE id=%s", (task_id,)
        ).fetchone() == (None,)
        assert connection.execute(
            "SELECT count(*) FROM formation.dispatch WHERE task_id=%s AND state_id IN (1,2,3,5)",
            (task_id,),
        ).fetchone() == (0,)
    assert (
        client.portal.call(
            lambda: expire(client.app.state.database, at=datetime.now(UTC) + timedelta(days=1))
        )
        == []
    )
    assert client.get(route + "/history").json()["items"] == history
    for operation in ("stops", "cancellations"):
        assert command(client, task_id, operation, key=f"later-{operation}").status_code == 409
    resumed = command(
        client,
        task_id,
        "resumptions",
        key="resume-cancelled",
        interruption_entry_id=body["entry_id"],
    )
    assert resumed.status_code == 409


def test_a_cancelled_task_still_delivers_and_accepts_its_pending_native_stop(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    from formation.scheduling_dispatch.stops import stopped
    from hangar.agent_harness.runtime import AgentHarness
    from hangar.task_delivery.admission import accept_start
    from hangar.task_delivery.stopping import StopController
    from wingman_wire.protocol import Stop

    client, agents = formation_client, project_agents
    task_id = UUID(accepted_task["task_id"])
    frame = active(database, task_id)
    client.portal.call(accept_start, hosting_database, agents.settings, frame)
    with psycopg.connect(database) as connection:
        connection.execute("UPDATE formation.dispatch SET first_sent_at=clock_timestamp()")
    response = command(client, task_id, "cancellations", key="cancel")
    assert response.status_code == 201 and response.json()["stopped_at"] is None
    with psycopg.connect(database) as connection:
        control = Stop.model_validate(
            connection.execute("SELECT body FROM formation.task_stop").fetchone()[0]
        )
    harness = AgentHarness(hosting_database, agents.settings, None)
    controller = StopController(hosting_database, agents.settings, harness)
    report = client.portal.call(controller.accept, control)
    assert report.state == "confirmed"
    client.portal.call(stopped, client.app.state.database, agents.settings.node_id, report)
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "cancelled"
    assert client.portal.call(harness.current, frame.dispatch_id)["state"] == "rejected"
