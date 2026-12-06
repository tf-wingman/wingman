"""Every role combination uses the same serial submission, review and correction loop."""

import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from formation.task.execution import delivery
from hangar.agent_registry.spawning import SpawnRequest, reserve
from hangar.conversation.record import EntryDraft, append
from wingman_wire.protocol import Delivery, Dispatch


@pytest.fixture
def workers(formation_client, project_agents, hosting_database):
    client, agents = formation_client, project_agents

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
                    (agents.drone,),
                )
            ).fetchone()
            request = SpawnRequest(
                actor={"kind": "commander"},
                node_id=agents.settings.node_id,
                label=f"Worker {index}",
                **definition,
                model="openai/gpt-6.1-terra",
                effort="low",
            )
            result = await reserve(connection, request, agents.settings)
            await connection.execute(
                "INSERT INTO hangar.thread_binding "
                "(instance_id,node_id,connector_id,provider_thread_ref) VALUES (%s,%s,1,%s)",
                (result["instance_id"], agents.settings.node_id, f"native-worker-{index}"),
            )
            await connection.execute(
                "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s", (result["instance_id"],)
            )
        return result["instance_id"]

    return [agents.drone, *[client.portal.call(spawn, index) for index in (1, 2)]]


def active(database, task_id):
    with psycopg.connect(database) as connection:
        body = connection.execute(
            "SELECT d.body FROM formation.dispatch d "
            "JOIN formation.task t ON t.active_dispatch_id=d.id WHERE t.id=%s",
            (task_id,),
        ).fetchone()[0]
    return Dispatch.model_validate(body)


def start(client, node_id, frame):
    client.portal.call(
        delivery,
        client.app.state.database,
        node_id,
        Delivery(
            type="delivery",
            dispatch_id=frame.dispatch_id,
            agent_id=frame.agent_id,
            state="started",
            observed_at=datetime.now(UTC),
        ),
    )


def finish(client, hosting_database, frame, kind, *, links=None):
    async def record():
        async with hosting_database.transaction() as connection:
            conversation = await (
                await connection.execute(
                    "SELECT id FROM hangar.conversation WHERE instance_id=%s", (frame.agent_id,)
                )
            ).fetchone()
            decision = {
                "kind": kind,
                "payload": {"comment": f"{kind} output", "attachments": []},
                "links": links or {},
            }
            entry = await append(
                connection,
                conversation["id"],
                EntryDraft(
                    kind="result",
                    actor={"kind": "agent", "id": frame.agent_id},
                    text=json.dumps(decision),
                    attachments=[],
                    task_id=frame.task_id,
                    dispatch_id=frame.dispatch_id,
                ),
            )
            return {
                "actor": {"kind": "agent", "id": str(frame.agent_id)},
                "kind": kind,
                "role": frame.role,
                "start_dispatch_id": str(frame.dispatch_id),
                "conversation_ref": {
                    "conversation_id": str(conversation["id"]),
                    "entry_id": str(entry["id"]),
                },
                "payload": decision["payload"],
                "links": links or {},
            }

    body = client.portal.call(record)
    response = client.post(
        f"/api/v1/tasks/{frame.task_id}/entries",
        json=body,
        headers={"Idempotency-Key": body["conversation_ref"]["entry_id"]},
    )
    return response


def create_tested(client, agents, assignee, tester, fixer):
    assert (
        client.post(
            "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "project"}
        ).status_code
        == 201
    )
    payload = {
        "title": "Review chain",
        "description": "Meet the original definition of done.",
        "attachments": [],
    }
    response = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": "tested-task"},
        json={
            "actor": {"kind": "agent", "id": str(agents.manager)},
            "creator_id": str(agents.manager),
            "project_id": str(agents.project_id),
            "assignee_id": str(assignee),
            "tester_id": str(tester),
            "fixer_id": str(fixer),
            "related_task_ids": [],
            "payload": payload,
        },
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["task_id"]), payload


@pytest.mark.parametrize("assignment", [(0, 1, 0), (0, 1, 2), (0, 0, 0), (0, 1, 1), (0, 0, 1)])
def test_two_correction_rounds_keep_exact_sources_for_every_role_preset(
    formation_client, project_agents, hosting_database, workers, database, assignment
):
    client, agents = formation_client, project_agents
    assignee, tester, fixer = [workers[index] for index in assignment]
    task_id, payload = create_tested(client, agents, assignee, tester, fixer)
    initial = active(database, task_id)
    start(client, agents.settings.node_id, initial)
    submitted = finish(client, hosting_database, initial, "submitted")
    assert submitted.status_code == 201, submitted.text
    original = submitted.json()["entry_id"]
    subject = original
    for _ in range(2):
        test = active(database, task_id)
        assert test.role == "tester" and test.agent_id == tester
        assert str(test.handoff.frozen_scope.entry_id) == original
        assert test.handoff.frozen_scope.payload.model_dump(mode="json") == payload
        actual_subject = test.handoff.fix or test.handoff.submission
        assert str(actual_subject.id) == subject
        start(client, agents.settings.node_id, test)
        finding = finish(
            client,
            hosting_database,
            test,
            "findings_submitted",
            links={"evaluated_submission_id": subject},
        )
        assert finding.status_code == 201, finding.text
        fix = active(database, task_id)
        assert fix.role == "fixer" and fix.agent_id == fixer
        assert str(fix.handoff.findings.id) == finding.json()["entry_id"]
        assert str(fix.handoff.submission.id) == subject
        start(client, agents.settings.node_id, fix)
        corrected = finish(
            client,
            hosting_database,
            fix,
            "fix_submitted",
            links={"findings_entry_id": finding.json()["entry_id"]},
        )
        assert corrected.status_code == 201, corrected.text
        subject = corrected.json()["entry_id"]
    final = active(database, task_id)
    start(client, agents.settings.node_id, final)
    accepted = finish(
        client, hosting_database, final, "done", links={"evaluated_submission_id": subject}
    )
    assert accepted.status_code == 201, accepted.text
    history = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert [row["kind"] for row in history] == [
        "created",
        "started",
        "submitted",
        "started",
        "findings_submitted",
        "started",
        "fix_submitted",
        "started",
        "findings_submitted",
        "started",
        "fix_submitted",
        "started",
        "done",
    ]
    assert [row["sequence"] for row in history] == list(range(1, 14))
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "done"


def test_tester_cannot_accept_another_submission_or_declare_failed(
    formation_client, project_agents, hosting_database, workers, database
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    first = active(database, task_id)
    start(client, agents.settings.node_id, first)
    assert finish(client, hosting_database, first, "submitted").status_code == 201
    tester = active(database, task_id)
    start(client, agents.settings.node_id, tester)
    wrong = finish(
        client, hosting_database, tester, "done", links={"evaluated_submission_id": str(uuid4())}
    )
    assert wrong.status_code == 409 and wrong.json()["code"] == "evaluation_mismatch"
    failed = finish(client, hosting_database, tester, "failed")
    assert failed.status_code == 409 and failed.json()["code"] == "invalid_outcome"
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "testing"
    assert len(client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]) == 4


def test_fixer_can_declare_unachievable_after_findings(
    formation_client, project_agents, hosting_database, workers, database
):
    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    first = active(database, task_id)
    start(client, agents.settings.node_id, first)
    submitted = finish(client, hosting_database, first, "submitted")
    tester = active(database, task_id)
    start(client, agents.settings.node_id, tester)
    finding = finish(
        client,
        hosting_database,
        tester,
        "findings_submitted",
        links={"evaluated_submission_id": submitted.json()["entry_id"]},
    )
    assert finding.status_code == 201, finding.text
    fixer = active(database, task_id)
    start(client, agents.settings.node_id, fixer)
    failed = finish(client, hosting_database, fixer, "failed")
    assert failed.status_code == 201 and failed.json()["status"] == "failed"
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "failed"


def test_registered_workers_receive_each_queued_review_and_fix_phase(
    formation_client, project_agents, hosting_database, workers, database
):
    from formation.scheduling_dispatch.backlog import ready
    from formation.scheduling_dispatch.registry import connect, register
    from wingman_wire.protocol import Register

    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    db, node_id = client.app.state.database, agents.settings.node_id
    generation, _ = client.portal.call(connect, db, node_id)
    client.portal.call(
        register,
        db,
        node_id,
        generation,
        Register(
            type="register",
            node_id=node_id,
            cluster_id=agents.settings.cluster_id,
            protocol_major=1,
            registration_id=uuid4(),
            part=0,
            final=True,
            instances=[
                {
                    "agent_id": agent,
                    "base_group": "drone",
                    "status": "idle",
                    "thread_state": "available",
                }
                for agent in workers
            ],
        ),
    )
    peers, links = {node_id: generation}, {}
    for role, kind in [
        ("assignee", "submitted"),
        ("tester", "findings_submitted"),
        ("fixer", "fix_submitted"),
        ("tester", "done"),
    ]:
        frame = active(database, task_id)
        assert frame.role == role
        assert client.portal.call(ready, db, peers, 0) == []
        outgoing = client.portal.call(ready, db, peers, 1)
        assert outgoing == [(node_id, generation, frame.model_dump(mode="json"))]
        start(client, node_id, frame)
        assert client.portal.call(ready, db, peers, 1) == []
        response = finish(client, hosting_database, frame, kind, links=links)
        assert response.status_code == 201, response.text
        key = "findings_entry_id" if kind == "findings_submitted" else "evaluated_submission_id"
        links = {key: response.json()["entry_id"]}
    assert client.portal.call(ready, db, peers, 1) == []


@pytest.mark.parametrize("assignment", [(0, 1, 0), (0, 1, 2), (0, 0, 0), (0, 1, 1), (0, 0, 1)])
def test_hangar_executes_two_fix_rounds_and_replays_each_committed_result_once(
    formation_client, project_agents, hosting_database, workers, database, assignment
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import httpx
    from hangar.agent_harness.runtime import AgentHarness
    from hangar.coding_agent_connector.opencode import TurnResult
    from hangar.task_delivery.admission import accept_start
    from hangar.task_delivery.outbox import TaskOutbox
    from hangar.task_delivery.state import refresh
    from test_hangar_outbox import LostResponse, allow_retry

    client, agents = formation_client, project_agents
    task_id, payload = create_tested(client, agents, *[workers[index] for index in assignment])
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(),
    )
    worker = AgentHarness(
        hosting_database,
        agents.settings,
        SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace()))),
    )
    outputs = []
    for index, kind in enumerate(
        [
            "submitted",
            "findings_submitted",
            "fix_submitted",
            "findings_submitted",
            "fix_submitted",
            "done",
        ]
    ):
        frame = active(database, task_id)
        stored = client.portal.call(accept_start, hosting_database, agents.settings, frame)
        assert client.portal.call(accept_start, hosting_database, agents.settings, frame) == stored
        with psycopg.connect(database) as connection:
            prompt = connection.execute(
                "SELECT text FROM hangar.conversation_entry WHERE id=%s",
                (stored["input_entry_id"],),
            ).fetchone()[0]
        assert f"Acting role: {frame.role}" in prompt
        assert payload["description"] in prompt
        links = {}
        if frame.role == "tester":
            subject = frame.handoff.fix or frame.handoff.submission
            links = {"evaluated_submission_id": str(subject.id)}
            assert str(subject.id) in prompt
        elif frame.role == "fixer":
            links = {"findings_entry_id": str(frame.handoff.findings.id)}
            assert str(frame.handoff.findings.id) in prompt
        text = json.dumps(
            {
                "kind": kind,
                "payload": {"comment": f"Native {kind} {index}", "attachments": []},
                "links": links,
            }
        )
        provider.run_turn.return_value = TurnResult(text, "end_turn", f"native-{index}", None)
        result = client.portal.call(worker.process, frame.dispatch_id)
        assert result["state"] == "completed"
        outputs.append(result["output_entry_id"])
        assert provider.run_turn.call_args.args[2] == str(frame.dispatch_id)
        assert provider.run_turn.call_args.args[1] == [{"type": "text", "text": prompt}]
        reports = client.portal.call(refresh, hosting_database, agents.settings.node_id)
        assert len(reports) == 1 and reports[0].state == "started"
        early = TaskOutbox(
            hosting_database,
            agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
            transport=httpx.ASGITransport(client.app),
        )
        assert client.portal.call(early.drain) == {frame.dispatch_id}
        allow_retry(database)
        client.portal.call(delivery, client.app.state.database, agents.settings.node_id, reports[0])
        transport = LostResponse(client.app)
        outbox = TaskOutbox(
            hosting_database,
            agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
            transport=transport,
        )
        assert client.portal.call(outbox.drain) == set()
        allow_retry(database)
        assert client.portal.call(outbox.drain) == set()
        assert len(transport.requests) == 2 and transport.requests[0] == transport.requests[1]
        # Replaying a completed start reads the saved evidence; it cannot run another turn.
        replay = client.portal.call(accept_start, hosting_database, agents.settings, frame)
        assert replay["state_id"] == 2
        assert client.portal.call(worker.process, frame.dispatch_id) == result
    assert provider.run_turn.await_count == 6
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "done"
    history = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert len(history) == 13
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.thread_turn").fetchone() == (6,)
        assert connection.execute("SELECT count(*) FROM hangar.task_delivery").fetchone() == (6,)
        linked = connection.execute(
            "SELECT conversation_entry_id FROM hangar.conversation_entry_in_task_entry "
            "WHERE conversation_entry_id=ANY(%s)",
            (outputs,),
        ).fetchall()
        assert {row[0] for row in linked} == set(outputs)


@pytest.mark.parametrize("role", ["assignee", "tester", "fixer"])
@pytest.mark.parametrize("issuer", ["commander", "agent"])
def test_agent_pause_resumes_the_same_thread_role_phase_and_handoff(
    formation_client, project_agents, hosting_database, workers, database, role, issuer
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import httpx
    from hangar.agent_harness.runtime import AgentHarness
    from hangar.coding_agent_connector.opencode import TurnResult
    from hangar.task_delivery.admission import accept_start
    from hangar.task_delivery.outbox import TaskOutbox
    from hangar.task_delivery.state import refresh
    from test_hangar_outbox import allow_retry

    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    initial = active(database, task_id)
    if role != "assignee":
        start(client, agents.settings.node_id, initial)
        assert finish(client, hosting_database, initial, "submitted").status_code == 201
    if role == "fixer":
        tester = active(database, task_id)
        start(client, agents.settings.node_id, tester)
        assert (
            finish(
                client,
                hosting_database,
                tester,
                "findings_submitted",
                links={"evaluated_submission_id": str(tester.handoff.submission.id)},
            ).status_code
            == 201
        )
    original = active(database, task_id)
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(
            return_value=TurnResult(
                json.dumps(
                    {
                        "kind": "paused",
                        "payload": {"comment": "Need the signed ledger", "attachments": []},
                    }
                ),
                "end_turn",
                "native-pause",
                None,
            )
        ),
    )
    runtime = SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace())))
    harness = AgentHarness(hosting_database, agents.settings, runtime)
    outbox = TaskOutbox(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=httpx.ASGITransport(client.app),
    )
    client.portal.call(accept_start, hosting_database, agents.settings, original)
    first_result = client.portal.call(harness.process, original.dispatch_id)
    reports = client.portal.call(refresh, hosting_database, agents.settings.node_id)
    client.portal.call(delivery, client.app.state.database, agents.settings.node_id, reports[0])
    client.portal.call(outbox.drain)
    route = f"/api/v1/tasks/{task_id}"
    paused = client.get(route).json()
    phase = {"assignee": "in_progress", "tester": "testing", "fixer": "fixing"}[role]
    assert paused["status"] == "paused" and paused["prior_phase"] == phase
    assert paused["pause"]["role"] == role
    assert paused["pause"]["reason"] == "Need the signed ledger"
    for sql in [
        "UPDATE formation.task SET paused_status_id=1 WHERE id=%s",
        "UPDATE formation.task SET pause_entry_id=NULL WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(sql, (task_id,))
    actor = {"kind": issuer}
    if issuer == "agent":
        actor["id"] = str(agents.manager)
    body = {
        "actor": actor,
        "reason": "The signed ledger is available",
        "interruption_entry_id": paused["pause"]["entry_id"],
    }
    wrong = client.post(
        route + "/resumptions",
        json=body | {"interruption_entry_id": str(uuid4())},
        headers={"Idempotency-Key": "wrong-pause"},
    )
    assert wrong.status_code == 409 and wrong.json()["code"] == "interruption_mismatch"
    response = client.post(route + "/resumptions", json=body, headers={"Idempotency-Key": "resume"})
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "paused" and response.json()["prior_phase"] == phase
    repeated = client.post(route + "/resumptions", json=body, headers={"Idempotency-Key": "resume"})
    assert repeated.json() == response.json()
    second = client.post(
        route + "/resumptions", json=body, headers={"Idempotency-Key": "another-resume"}
    )
    assert second.status_code == 409 and second.json()["code"] == "resumption_pending"
    resumed = active(database, task_id)
    assert resumed.operation == "resume" and resumed.agent_id == original.agent_id
    assert resumed.role == original.role and resumed.dispatch_id != original.dispatch_id
    assert resumed.handoff == original.handoff and resumed.payload == original.payload
    assert [entry.sequence for entry in resumed.history] == sorted(
        entry.sequence for entry in resumed.history
    )
    assert [entry.kind for entry in resumed.history][-2:] == ["paused", "resumed"]
    assert client.portal.call(harness.process, original.dispatch_id) == first_result
    assert provider.run_turn.await_count == 1
    client.portal.call(accept_start, hosting_database, agents.settings, resumed)
    assert client.get(route).json()["status"] == "paused"
    kind = {"assignee": "submitted", "tester": "done", "fixer": "fix_submitted"}[role]
    links = {}
    if role == "tester":
        links = {"evaluated_submission_id": str(original.handoff.submission.id)}
    elif role == "fixer":
        links = {"findings_entry_id": str(original.handoff.findings.id)}
    provider.run_turn.return_value = TurnResult(
        json.dumps(
            {
                "kind": kind,
                "payload": {"comment": "Continued work", "attachments": []},
                "links": links,
            }
        ),
        "end_turn",
        "native-resume",
        None,
    )
    result = client.portal.call(harness.process, resumed.dispatch_id)
    assert result["state"] == "completed" and provider.run_turn.await_count == 2
    assert [call.args[0] for call in runtime.bind.await_args_list] == [
        runtime.bind.await_args.args[0]
    ] * 2
    reports = client.portal.call(refresh, hosting_database, agents.settings.node_id)
    assert len(reports) == 1
    assert client.portal.call(outbox.drain) == {resumed.dispatch_id}
    client.portal.call(delivery, client.app.state.database, agents.settings.node_id, reports[0])
    restored = client.get(route).json()
    assert (
        restored["status"] == phase
        and restored["pause"] is None
        and restored["prior_phase"] is None
    )
    allow_retry(database)
    client.portal.call(outbox.drain)
    assert client.get(route).json()["status"] == kind
    assert client.get(route + "/history").json()["items"][-4]["kind"] == "paused"
    stale = client.post(route + "/resumptions", json=body, headers={"Idempotency-Key": "old-pause"})
    assert stale.status_code == 409
