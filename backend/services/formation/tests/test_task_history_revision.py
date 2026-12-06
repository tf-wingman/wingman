"""Historical detail reconstructs accepted scope and interruption state at its sequence."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from formation.scheduling_dispatch.stops import stopped
from test_review_lifecycle import active, create_tested, finish, start
from test_review_lifecycle import workers as workers
from test_task_annotation import annotate
from test_task_replacement import confirmation, replacement
from test_task_replacement import successors as successors
from test_task_stop import command


def revision(client, task_id, sequence):
    response = client.get(f"/api/v1/tasks/{task_id}", params={"sequence": sequence})
    assert response.status_code == 200, response.text
    return response.json()


def test_history_preserves_scope_and_every_phase_through_review_and_correction(
    formation_client, project_agents, hosting_database, workers, database
):
    client, agents = formation_client, project_agents
    task_id, payload = create_tested(client, agents, *workers)
    history = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert all(
        datetime.fromisoformat(row["at"]).utcoffset().total_seconds() == 0 for row in history
    )
    initial = active(database, task_id)
    start(client, agents.settings.node_id, initial)
    amendment = {"title": "Revised reconciliation", "description": "Use the signed ledger"}
    amended = annotate(
        client,
        task_id,
        key="amend",
        kind="scope_amendment",
        actor={"kind": "agent", "id": str(agents.manager)},
        amendment=amendment,
    )
    assert amended.status_code == 201, amended.text
    # The real update path must finish delivering the scope appendage before handoff.
    import psycopg
    from formation.task.execution import delivery
    from wingman_wire.protocol import Delivery

    with psycopg.connect(database) as connection:
        update_id = connection.execute(
            "SELECT id FROM formation.dispatch WHERE operation='update'"
        ).fetchone()[0]
    client.portal.call(
        delivery,
        client.app.state.database,
        agents.settings.node_id,
        Delivery(
            type="delivery",
            dispatch_id=update_id,
            agent_id=initial.agent_id,
            state="delivered",
            observed_at=datetime.now(UTC),
        ),
    )
    submitted = finish(client, hosting_database, initial, "submitted")
    assert submitted.status_code == 201, submitted.text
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
    fixer = active(database, task_id)
    start(client, agents.settings.node_id, fixer)
    corrected = finish(
        client,
        hosting_database,
        fixer,
        "fix_submitted",
        links={"findings_entry_id": findings.json()["entry_id"]},
    )
    assert corrected.status_code == 201, corrected.text
    retest = active(database, task_id)
    start(client, agents.settings.node_id, retest)
    done = finish(
        client,
        hosting_database,
        retest,
        "done",
        links={"evaluated_submission_id": corrected.json()["entry_id"]},
    )
    assert done.status_code == 201, done.text
    log = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert [entry["to_status"] for entry in log] == [
        "created",
        "in_progress",
        "in_progress",
        "submitted",
        "testing",
        "findings_submitted",
        "fixing",
        "fix_submitted",
        "testing",
        "done",
    ]
    for entry in log:
        historical = revision(client, task_id, entry["sequence"])
        assert historical["status"] == entry["to_status"]
        assert historical["sequence"] == entry["sequence"]
        assert historical["original_payload"] == payload
        assert historical["effective_payload"] == (
            payload if entry["sequence"] < 3 else payload | amendment
        )
        assert historical["active_role"] == {
            "in_progress": "assignee",
            "testing": "tester",
            "fixing": "fixer",
        }.get(entry["to_status"])
        assert historical["pause"] is None and historical["stop"] is None
    earlier = revision(client, task_id, 2)
    assert earlier["dispatch_state"] == "started"
    bounded = client.get(f"/api/v1/tasks/{task_id}/history?sequence=3&limit=1").json()
    first_cursor = bounded["next_cursor"]
    frozen = list(bounded["items"])
    cursor = first_cursor
    while cursor:
        page = client.get(
            f"/api/v1/tasks/{task_id}/history", params={"sequence": 3, "cursor": cursor}
        ).json()
        frozen.extend(page["items"])
        cursor = page["next_cursor"]
    assert frozen == log[:3]
    assert (
        client.get(
            f"/api/v1/tasks/{task_id}/history", params={"sequence": 4, "cursor": first_cursor}
        ).status_code
        == 422
    )
    assert client.get(f"/api/v1/tasks/{task_id}?sequence=0").status_code == 422
    assert client.get(f"/api/v1/tasks/{task_id}?sequence=999").status_code == 422
    assert client.get(f"/api/v1/tasks/{uuid4()}?sequence=1").status_code == 404


def test_pause_stop_resume_and_cancellation_do_not_rewrite_earlier_detail(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, task_id = formation_client, accepted_task["task_id"]
    initial = active(database, UUID(task_id))
    start(client, project_agents.settings.node_id, initial)
    paused = finish(client, hosting_database, initial, "paused")
    assert paused.status_code == 201, paused.text
    before = revision(client, task_id, 3)
    held = command(client, task_id, "stops", key="stop").json()
    assert revision(client, task_id, 4)["prior_phase"] == "paused"
    resumed = command(
        client, task_id, "resumptions", key="resume", interruption_entry_id=held["entry_id"]
    )
    assert resumed.status_code == 201, resumed.text
    restored = revision(client, task_id, 5)
    assert restored["status"] == "paused" and restored["pause"] == before["pause"]
    assert restored["stop"] is None and restored["prior_phase"] == "in_progress"
    assert restored["dispatch_state"] is None
    cancelled = command(client, task_id, "cancellations", key="cancel")
    assert cancelled.status_code == 201, cancelled.text
    assert revision(client, task_id, 3) == before
    assert revision(client, task_id, 6)["status"] == "cancelled"


def test_stop_confirmation_and_replacement_do_not_leak_into_old_task_revision(
    formation_client, project_agents, hosting_database, workers, successors, database
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    start(client, agents.settings.node_id, active(database, task_id))
    held = command(client, task_id, "stops", key="stop")
    assert held.status_code == 201, held.text
    before = revision(client, task_id, 3)
    assert before["stop"]["state"] == "pending" and before["stop"]["stopped_at"] is None
    replaced = replacement(client, agents, task_id, successors)
    assert replaced.status_code == 201, replaced.text
    client.portal.call(
        stopped,
        client.app.state.database,
        agents.settings.node_id,
        confirmation(database, "confirmed"),
    )
    assert revision(client, task_id, 3) == before
    after = revision(client, task_id, 4)
    assert after["status"] == "cancelled"
    assert after["successor_id"] == replaced.json()["successor_id"]
    assert after["stop"]["entry_id"] == before["stop"]["entry_id"]
    assert after["stop"]["stopped_at"] is None
    current = client.get(f"/api/v1/tasks/{task_id}").json()
    assert current["stop"]["state"] == "confirmed" and current["stop"]["stopped_at"] is not None
