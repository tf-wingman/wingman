"""A held successor preserves its inherited stop gate across interruptions and recovery."""

from uuid import UUID

import psycopg
import pytest
from formation.scheduling_dispatch.stops import stopped
from formation.task.replacement import release_ready
from hangar.task_delivery.admission import accept_start
from test_review_lifecycle import active, start
from test_review_lifecycle import workers as workers
from test_task_annotation import annotate
from test_task_replacement import confirmation, replacement
from test_task_replacement import successors as successors
from test_task_stop import command


def test_stopping_and_resuming_a_held_successor_cannot_release_its_predecessor_gate(
    formation_client, project_agents, accepted_task, hosting_database, successors, database
):
    client, agents = formation_client, project_agents
    task_id = UUID(accepted_task["task_id"])
    start(client, agents.settings.node_id, active(database, task_id))
    result = replacement(client, agents, task_id, successors).json()
    new_id = UUID(result["successor_id"])
    stopped_new = command(client, new_id, "stops", key="stop-new").json()
    resumed = command(
        client,
        new_id,
        "resumptions",
        key="resume-new",
        interruption_entry_id=stopped_new["entry_id"],
    )
    assert resumed.status_code == 201 and resumed.json()["dispatch_id"] is None
    comment = annotate(client, new_id, key="held-comment")
    assert comment.status_code == 201
    client.portal.call(release_ready, client.app.state.database)
    assert client.get(f"/api/v1/tasks/{new_id}").json()["dispatch_state"] is None
    client.portal.call(
        stopped,
        client.app.state.database,
        agents.settings.node_id,
        confirmation(database, "confirmed"),
    )
    dispatched = active(database, new_id)
    assert [entry.kind for entry in dispatched.history] == ["stopped", "resumed", "comment"]
    assert str(dispatched.history[-1].id) == comment.json()["entry_id"]
    client.portal.call(accept_start, hosting_database, agents.settings, dispatched)
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM hangar.conversation_entry WHERE dispatch_id=%s",
            (dispatched.dispatch_id,),
        ).fetchone() == (1,)


def test_replacing_a_held_successor_still_waits_for_the_original_execution(
    formation_client, project_agents, accepted_task, hosting_database, workers, successors, database
):
    client, agents = formation_client, project_agents
    task_id = UUID(accepted_task["task_id"])
    start(client, agents.settings.node_id, active(database, task_id))
    first = replacement(client, agents, task_id, successors).json()
    middle = UUID(first["successor_id"])
    second = replacement(
        client,
        agents,
        middle,
        [workers[1], workers[2], workers[1]],
        key="second",
    )
    assert second.status_code == 201, second.text
    final = UUID(second.json()["successor_id"])
    assert second.json()["state"] == "waiting_for_stop"
    client.portal.call(release_ready, client.app.state.database)
    assert client.get(f"/api/v1/tasks/{final}").json()["dispatch_state"] is None
    client.portal.call(
        stopped,
        client.app.state.database,
        agents.settings.node_id,
        confirmation(database, "confirmed"),
    )
    assert client.get(f"/api/v1/tasks/{middle}").json()["status"] == "cancelled"
    frame = active(database, final)
    client.portal.call(accept_start, hosting_database, agents.settings, frame)
    assert frame.agent_id == workers[1]
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM hangar.thread_turn WHERE instance_id=ANY(%s)",
            (successors,),
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT count(*) FROM formation.task_replacement WHERE activated_at IS NOT NULL"
        ).fetchone() == (2,)


def test_stop_confirmation_and_successor_activation_roll_back_together(
    formation_client,
    project_agents,
    accepted_task,
    hosting_database,
    successors,
    database,
    monkeypatch,
):
    import importlib

    from formation.task.replacement import activate

    client, agents = formation_client, project_agents
    task_id = UUID(accepted_task["task_id"])
    start(client, agents.settings.node_id, active(database, task_id))
    result = replacement(client, agents, task_id, successors).json()
    report = confirmation(database, "confirmed")

    async def crash(*args):
        raise RuntimeError("Crash after confirmation, before successor release")

    module = importlib.import_module("formation.scheduling_dispatch.stops")
    monkeypatch.setattr(module, "activate", crash)
    with pytest.raises(RuntimeError, match="Crash after confirmation"):
        client.portal.call(stopped, client.app.state.database, agents.settings.node_id, report)
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT state_id FROM formation.task_stop").fetchone() == (1,)
    new_id = UUID(result["successor_id"])
    assert client.get(f"/api/v1/tasks/{new_id}").json()["dispatch_state"] is None
    monkeypatch.setattr(module, "activate", activate)
    for _ in range(2):
        client.portal.call(stopped, client.app.state.database, agents.settings.node_id, report)
    assert active(database, new_id).agent_id == successors[0]
    client.portal.call(release_ready, client.app.state.database)
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM formation.dispatch WHERE task_id=%s",
            (new_id,),
        ).fetchone() == (1,)
