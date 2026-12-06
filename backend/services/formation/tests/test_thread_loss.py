"""A lost completed Assignee does not stop separate reviewers; losing a future Fixer does."""

from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest
from hangar.agent_registry.lifecycle import record_thread_loss
from test_review_lifecycle import active, create_tested, finish, start
from test_review_lifecycle import workers as workers
from test_task_stop import command


def lose(client, db, database, agent_id, node_id):
    async def record():
        async with db.transaction() as connection:
            return await record_thread_loss(connection, agent_id, node_id)

    event_id = client.portal.call(record)
    with psycopg.connect(database) as connection:
        reference = connection.execute(
            "SELECT b.provider_thread_ref,l.observed_at,l.reason FROM hangar.thread_binding b "
            "JOIN hangar.thread_loss l ON l.thread_binding_id=b.id WHERE l.id=%s",
            (event_id,),
        ).fetchone()
    return str(event_id), {
        "node_id": str(node_id),
        "agent_id": str(agent_id),
        "thread_ref": reference[0],
        "observed_at": reference[1].isoformat(),
        "reason": reference[2],
    }


@pytest.mark.parametrize(
    "assignment,phase,lost,affected",
    [
        ((0, 1, 2), "created", 0, ["assignee"]),
        ((0, 1, 2), "submitted", 0, []),
        ((0, 1, 0), "submitted", 0, ["fixer"]),
        ((0, 1, 0), "testing", 0, ["fixer"]),
        ((0, 1, 2), "fixing", 1, ["tester"]),
        ((0, 1, 2), "paused", 0, []),
        ((0, 1, 2), "stopped_by_user", 0, ["assignee"]),
        ((0, 1, 2), "done", 1, []),
    ],
)
def test_loss_cancels_only_if_one_of_the_lost_instances_roles_can_still_act(
    formation_client,
    project_agents,
    hosting_database,
    workers,
    database,
    assignment,
    phase,
    lost,
    affected,
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *[workers[index] for index in assignment])
    route = f"/api/v1/tasks/{task_id}"
    for _ in range(10):
        status = client.get(route).json()["status"]
        if status == phase:
            break
        frame = active(database, task_id)
        if phase == "stopped_by_user" and status == "in_progress":
            assert command(client, task_id, "stops", key="stop").status_code == 201
        elif phase == "paused" and status == "fixing":
            assert finish(client, hosting_database, frame, "paused").status_code == 201
        elif status in ("created", "submitted", "findings_submitted", "fix_submitted"):
            start(client, agents.settings.node_id, frame)
        else:
            links = {}
            if frame.role == "tester":
                subject = frame.handoff.fix or frame.handoff.submission
                links = {"evaluated_submission_id": str(subject.id)}
            elif frame.role == "fixer":
                links = {"findings_entry_id": str(frame.handoff.findings.id)}
            kind = {
                "assignee": "submitted",
                "tester": "done" if phase == "done" else "findings_submitted",
                "fixer": "fix_submitted",
            }[frame.role]
            assert finish(client, hosting_database, frame, kind, links=links).status_code == 201
    assert status == phase
    before = client.get(route + "/history").json()["items"]
    key, body = lose(client, hosting_database, database, workers[lost], agents.settings.node_id)
    response = client.post(
        "/api/v1/runtime/thread-losses", json=body, headers={"Idempotency-Key": key}
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["task_id"] == str(task_id) and data["affected_roles"] == affected
    assert data["status"] == ("cancelled" if affected else phase)
    replay = client.post(
        "/api/v1/runtime/thread-losses", json=body, headers={"Idempotency-Key": key}
    )
    assert replay.json() == data
    history = client.get(route + "/history").json()["items"]
    assert history[: len(before)] == before
    if affected:
        assert [entry["kind"] for entry in history[-2:]] == ["comment", "cancelled"]
        comment = history[-2]
        assert (
            comment["actor"]["kind"] == "system"
            and str(workers[lost]) in comment["payload"]["comment"]
        )
        assert phase in comment["payload"]["comment"]
        assert all(role in comment["payload"]["comment"] for role in affected)
        assert data["entry_id"] == history[-1]["id"]
        with psycopg.connect(database) as connection:
            target = connection.execute("SELECT body FROM formation.task_stop").fetchone()[0]
        if phase in ("testing", "fixing"):
            assert target["agent_id"] != str(
                workers[lost]
            )  # Stop the current worker, not the lost future role.
    else:
        assert history == before and data["entry_id"] is None
        if phase == "submitted":
            tester = active(database, task_id)
            start(client, agents.settings.node_id, tester)
            assert (
                finish(
                    client,
                    hosting_database,
                    tester,
                    "done",
                    links={"evaluated_submission_id": str(tester.handoff.submission.id)},
                ).status_code
                == 201
            )
            assert client.get(route).json()["status"] == "done"


def test_loss_of_an_unassigned_instance_has_no_task_to_cancel(
    formation_client, project_agents, hosting_database, database
):
    client, agents = formation_client, project_agents
    key, body = lose(client, hosting_database, database, agents.drone, agents.settings.node_id)
    response = client.post(
        "/api/v1/runtime/thread-losses", json=body, headers={"Idempotency-Key": key}
    )
    assert response.status_code == 201 and response.json() == {
        "agent_id": str(agents.drone),
        "task_id": None,
        "affected_roles": [],
        "status": None,
        "entry_id": None,
    }


def test_loss_must_match_the_ended_instances_saved_node_and_thread(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, agents = formation_client, project_agents
    body = {
        "node_id": str(agents.settings.node_id),
        "agent_id": str(agents.drone),
        "thread_ref": "native-drone",
        "observed_at": datetime.now(UTC).isoformat(),
        "reason": "provider_confirmed",
    }
    response = client.post(
        "/api/v1/runtime/thread-losses", json=body, headers={"Idempotency-Key": "not-ended"}
    )
    assert response.status_code == 409
    key, body = lose(client, hosting_database, database, agents.drone, agents.settings.node_id)
    for index, change in enumerate(({"node_id": str(uuid4())}, {"thread_ref": "another-thread"})):
        response = client.post(
            "/api/v1/runtime/thread-losses",
            json=body | change,
            headers={"Idempotency-Key": f"wrong-{index}"},
        )
        assert response.status_code == 409
    assert client.get("/api/v1/tasks/" + accepted_task["task_id"]).json()["status"] == "created"
    accepted = client.post(
        "/api/v1/runtime/thread-losses", json=body, headers={"Idempotency-Key": key}
    )
    assert accepted.status_code == 201
    changed = client.post(
        "/api/v1/runtime/thread-losses",
        json=body | {"reason": "Changed report"},
        headers={"Idempotency-Key": key},
    )
    assert changed.status_code == 409 and changed.json()["code"] == "idempotency_conflict"


def test_node_reporter_replays_a_lost_response_after_formation_commits(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    from hangar.agent_registry.thread_loss_reporter import ThreadLossReporter
    from test_hangar_outbox import LostResponse

    client, agents = formation_client, project_agents
    lose(client, hosting_database, database, agents.drone, agents.settings.node_id)
    transport = LostResponse(client.app)
    reporter = ThreadLossReporter(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=transport,
    )
    assert client.portal.call(reporter.drain) == 0
    route = "/api/v1/tasks/" + accepted_task["task_id"]
    assert client.get(route).json()["status"] == "cancelled"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT reported_at,response_body FROM hangar.thread_loss"
        ).fetchone() == (None, None)
    assert client.portal.call(reporter.drain) == 1
    assert len(transport.requests) == 2 and transport.requests[0] == transport.requests[1]
    assert client.portal.call(reporter.drain) == 0
    assert [entry["kind"] for entry in client.get(route + "/history").json()["items"]] == [
        "created",
        "comment",
        "cancelled",
    ]
    with psycopg.connect(database) as connection:
        recorded, body = connection.execute(
            "SELECT reported_at,response_body FROM hangar.thread_loss"
        ).fetchone()
        assert recorded is not None and body["task_id"] == accepted_task["task_id"]
        assert body["status"] == "cancelled" and body["affected_roles"] == ["assignee"]


def test_node_reporter_does_not_acknowledge_a_response_for_another_instance(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    import httpx
    from hangar.agent_registry.thread_loss_reporter import ThreadLossReporter

    client, agents = formation_client, project_agents
    lose(client, hosting_database, database, agents.drone, agents.settings.node_id)

    class WrongResponse(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            response = await httpx.ASGITransport(client.app).handle_async_request(request)
            if request.method != "POST":
                return response
            await response.aread()
            body = response.json()
            body["agent_id"] = str(uuid4())
            return httpx.Response(201, json=body)

    reporter = ThreadLossReporter(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=WrongResponse(),
    )
    assert client.portal.call(reporter.drain) == 0
    assert reporter.last_error == "thread_loss_unconfirmed"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT reported_at,response_body FROM hangar.thread_loss"
        ).fetchone() == (None, None)
