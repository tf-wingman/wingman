"""Successor reservation cancels all old roles and cannot bypass uncertain native stops."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID

import psycopg
import pytest
from formation.scheduling_dispatch.stops import stopped
from formation.task.replacement import release_ready
from hangar.agent_registry.spawning import SpawnRequest, reserve
from hangar.task_delivery.admission import accept_start
from test_review_lifecycle import active, create_tested, finish, start
from test_review_lifecycle import workers as workers
from test_task_stop import command
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Dispatch, Stopped


@pytest.fixture
def successors(formation_client, project_agents, hosting_database):
    async def spawn(index):
        async with hosting_database.transaction() as connection:
            definition = await (
                await connection.execute(
                    "SELECT g.group_id,t.template_id,h.harness_id,a.workspace "
                    "FROM hangar.agent_instance a "
                    "JOIN hangar.agent_group_revision g ON g.id=a.group_revision_id "
                    "JOIN hangar.agent_template_revision t ON t.id=a.template_revision_id "
                    "JOIN hangar.harness_profile_revision h ON h.id=a.harness_revision_id "
                    "WHERE a.id=%s",
                    (project_agents.drone,),
                )
            ).fetchone()
            result = await reserve(
                connection,
                SpawnRequest(
                    actor={"kind": "commander"},
                    node_id=project_agents.settings.node_id,
                    label=f"Successor {index}",
                    **definition,
                    model="openai/gpt-6.1-terra",
                    effort="low",
                ),
                project_agents.settings,
            )
            await connection.execute(
                "INSERT INTO hangar.thread_binding "
                "(instance_id,node_id,connector_id,provider_thread_ref) VALUES (%s,%s,1,%s)",
                (
                    result["instance_id"],
                    project_agents.settings.node_id,
                    f"native-successor-{index}",
                ),
            )
            await connection.execute(
                "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s", (result["instance_id"],)
            )
        return result["instance_id"]

    return [formation_client.portal.call(spawn, index) for index in range(3)]


def replacement(client, agents, task_id, successors, *, key="replace", **changes):
    body = {
        "actor": {"kind": "agent", "id": str(agents.manager)},
        "reason": "Continue with a fresh team",
        "successor": {
            "assignee_id": str(successors[0]),
            "tester_id": str(successors[1]),
            "fixer_id": str(successors[2]),
            "related_task_ids": [],
            "payload": {
                "title": "Continue the review",
                "description": "Finish the remaining work and verify the recorded findings.",
                "attachments": [],
            },
        },
    } | changes
    return client.post(
        f"/api/v1/tasks/{task_id}/replacements", json=body, headers={"Idempotency-Key": key}
    )


def confirmation(database, state):
    with psycopg.connect(database) as connection:
        frame = connection.execute(
            "SELECT body FROM formation.task_stop WHERE body IS NOT NULL"
        ).fetchone()[0]
    return Stopped(
        type="stopped",
        stop_id=frame["stop_id"],
        target_start_dispatch_id=frame["target_start_dispatch_id"],
        agent_id=frame["agent_id"],
        state=state,
        observed_at=datetime.now(UTC),
    )


@pytest.mark.parametrize(
    "phase", ["created", "in_progress", "testing", "fixing", "paused", "stopped_by_user"]
)
def test_replacement_cancels_all_roles_and_holds_successor_through_uncertain_stop(
    formation_client, project_agents, hosting_database, workers, successors, database, phase
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    initial = active(database, task_id)
    if phase != "created":
        start(client, agents.settings.node_id, initial)
    if phase in ("testing", "fixing"):
        submitted = finish(client, hosting_database, initial, "submitted")
        testing = active(database, task_id)
        start(client, agents.settings.node_id, testing)
        if phase == "fixing":
            assert (
                finish(
                    client,
                    hosting_database,
                    testing,
                    "findings_submitted",
                    links={"evaluated_submission_id": submitted.json()["entry_id"]},
                ).status_code
                == 201
            )
            start(client, agents.settings.node_id, active(database, task_id))
    if phase == "paused":
        assert finish(client, hosting_database, initial, "paused").status_code == 201
    if phase == "stopped_by_user":
        assert command(client, task_id, "stops", key="stop").status_code == 201
    previous = client.get(f"/api/v1/tasks/{task_id}").json()
    before = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(
            pool.map(lambda _: replacement(client, agents, task_id, successors), range(3))
        )
    assert all(response.status_code == 201 for response in responses), [r.text for r in responses]
    result = responses[0].json()
    assert all(response.json() == result for response in responses)
    new_id = UUID(result["successor_id"])
    old = client.get(f"/api/v1/tasks/{task_id}").json()
    successor = client.get(f"/api/v1/tasks/{new_id}").json()
    assert old["status"] == "cancelled" and old["roles"] == previous["roles"]
    assert old["successor_id"] == str(new_id)
    assert successor["status"] == "created" and successor["related_task_ids"] == [str(task_id)]
    assert [
        successor["roles"][role]["agent"]["id"] for role in ("assignee", "tester", "fixer")
    ] == [str(id) for id in successors]
    description = successor["original_payload"]["description"]
    for entry in before:
        assert (
            str(entry["id"]) in description and entry["payload"].get("comment", "") in description
        )
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.task_replacement").fetchone() == (
            1,
        )
        assert connection.execute("SELECT count(*) FROM formation.task").fetchone() == (2,)
        assert connection.execute(
            "SELECT count(*) FROM formation.dispatch WHERE task_id=%s AND state_id IN (1,2,3,5)",
            (task_id,),
        ).fetchone() == (0,)
        new_frame = Dispatch.model_validate(
            connection.execute(
                "SELECT d.body FROM formation.task_replacement r "
                "JOIN formation.dispatch d ON d.id=r.successor_dispatch_id"
            ).fetchone()[0]
        )
    if phase not in ("created", "paused"):
        assert result["state"] == "waiting_for_stop" and successor["dispatch_state"] is None
        with pytest.raises(ApiError, match="current eligible"):
            client.portal.call(accept_start, hosting_database, agents.settings, new_frame)
        client.portal.call(
            stopped,
            client.app.state.database,
            agents.settings.node_id,
            confirmation(database, "uncertain"),
        )
        client.portal.call(release_ready, client.app.state.database)
        assert client.get(f"/api/v1/tasks/{new_id}").json()["dispatch_state"] is None
        client.portal.call(
            stopped,
            client.app.state.database,
            agents.settings.node_id,
            confirmation(database, "confirmed"),
        )
    else:
        assert result["state"] == "ready"
    assert active(database, new_id) == new_frame
    client.portal.call(accept_start, hosting_database, agents.settings, new_frame)
    start(client, agents.settings.node_id, new_frame)
    assert client.get(f"/api/v1/tasks/{new_id}").json()["status"] == "in_progress"
    stale = finish(client, hosting_database, initial, "submitted")
    assert stale.status_code == 409
    for operation in ("stops", "cancellations"):
        assert command(client, task_id, operation, key=f"old-{operation}").status_code == 409


def test_invalid_replacement_rolls_back_every_new_binding_and_old_stop(
    formation_client, project_agents, hosting_database, workers, successors, database
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    original = client.get(f"/api/v1/tasks/{task_id}").json()
    for actor in ({"kind": "commander"}, {"kind": "agent", "id": str(agents.creator)}):
        result = replacement(client, agents, task_id, successors, key=str(actor), actor=actor)
        assert result.status_code == 409 and result.json()["code"] == "replacement_requires_pm"
    result = replacement(client, agents, task_id, [successors[0], workers[1], successors[2]])
    assert result.status_code == 409 and result.json()["code"] == "worker_already_assigned"
    assert client.get(f"/api/v1/tasks/{task_id}").json() == original
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.task").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM formation.task_stop").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM formation.task_replacement").fetchone() == (
            0,
        )
        assert connection.execute("SELECT count(*) FROM formation.worker_binding").fetchone() == (
            3,
        )
