"""Participant input appends in order and scope changes remain PM-owned until submission."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import psycopg
from test_review_lifecycle import active, create_tested, finish, start
from test_review_lifecycle import workers as workers
from wingman_wire.protocol import Dispatch


def annotate(
    client, task_id, *, key, actor=None, kind="comment", comment="Additional input", **metadata
):
    return client.post(
        f"/api/v1/tasks/{task_id}/entries",
        headers={"Idempotency-Key": key},
        json={
            "actor": actor or {"kind": "commander"},
            "kind": kind,
            "payload": {"comment": comment, "attachments": []},
            **metadata,
        },
    )


def test_concurrent_duplicate_input_creates_one_entry_and_one_targeted_update(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task_id = formation_client, project_agents, UUID(accepted_task["task_id"])
    initial = active(database, task_id)
    with ThreadPoolExecutor(max_workers=6) as executor:
        responses = list(
            executor.map(lambda _: annotate(client, task_id, key="same-input"), range(6))
        )
    assert all(response.status_code == 201 for response in responses)
    assert all(response.json() == responses[0].json() for response in responses)
    with psycopg.connect(database) as connection:
        rows = connection.execute(
            "SELECT body FROM formation.dispatch WHERE operation='update'"
        ).fetchall()
    assert len(rows) == 1
    update = Dispatch.model_validate(rows[0][0])
    assert update.target_start_dispatch_id == initial.dispatch_id and update.source_sequence == 2
    assert update.agent_id == initial.agent_id and update.payload.comment == "Additional input"
    assert update.payload.model_dump(mode="json") == {
        "comment": "Additional input",
        "attachments": [],
    }
    assert active(database, task_id) == initial
    own = annotate(
        client,
        task_id,
        key="own-progress",
        kind="progress",
        actor={"kind": "agent", "id": str(agents.drone)},
        role="assignee",
    )
    assert own.status_code == 201
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM formation.dispatch WHERE operation='update'"
        ).fetchone() == (1,)


def test_only_the_pm_can_amend_working_scope_and_submission_freezes_it(
    formation_client, project_agents, hosting_database, workers, database
):
    client, agents = formation_client, project_agents
    task_id, original = create_tested(client, agents, *workers)
    pm = {"kind": "agent", "id": str(agents.manager)}
    amendment = {"description": "Reconcile against the revised signed ledger."}
    before = annotate(
        client, task_id, key="too-early", actor=pm, kind="scope_amendment", amendment=amendment
    )
    assert before.status_code == 409
    initial = active(database, task_id)
    start(client, agents.settings.node_id, initial)
    wrong = annotate(
        client, task_id, key="wrong-owner", kind="scope_amendment", amendment=amendment
    )
    assert wrong.status_code == 409
    accepted = annotate(
        client, task_id, key="amend", actor=pm, kind="scope_amendment", amendment=amendment
    )
    assert accepted.status_code == 201, accepted.text
    detail = client.get(f"/api/v1/tasks/{task_id}").json()
    assert detail["original_payload"] == original
    assert detail["effective_payload"] == original | amendment
    history = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert history[-1]["amendment"] == amendment
    with psycopg.connect(database) as connection:
        update = Dispatch.model_validate(
            connection.execute(
                "SELECT body FROM formation.dispatch WHERE operation='update'"
            ).fetchone()[0]
        )
        assert update.history[0].amendment.model_dump(mode="json") == amendment
        # This domain test supplies delivery evidence; runtime steering is tested separately.
        connection.execute("UPDATE formation.dispatch SET state_id=4 WHERE operation='update'")
    submitted = finish(client, hosting_database, initial, "submitted")
    assert submitted.status_code == 201
    tester = active(database, task_id)
    assert tester.handoff.frozen_scope.payload.model_dump(mode="json") == original | amendment
    comment = annotate(
        client, task_id, key="review-comment", comment="Check the signed ledger during review."
    )
    assert comment.status_code == 201, comment.text
    with psycopg.connect(database) as connection:
        update = Dispatch.model_validate(
            connection.execute(
                "SELECT body FROM formation.dispatch "
                "WHERE operation='update' AND source_entry_id=%s",
                (comment.json()["entry_id"],),
            ).fetchone()[0]
        )
        assert update.agent_id == tester.agent_id
        assert update.target_start_dispatch_id == tester.dispatch_id
        assert update.history[0].actor.kind == "commander"
    late = annotate(
        client,
        task_id,
        key="too-late",
        actor=pm,
        kind="scope_amendment",
        amendment={"title": "New scope"},
    )
    assert late.status_code == 409
    corrected = annotate(
        client,
        task_id,
        key="correction",
        kind="correction",
        links={"supersedes_entry_id": accepted.json()["entry_id"]},
    )
    assert corrected.status_code == 201
    assert (
        client.get(f"/api/v1/tasks/{task_id}").json()["effective_payload"] == original | amendment
    )


def test_answers_and_corrections_refer_to_existing_entries_of_the_same_task(
    formation_client, accepted_task
):
    client, task_id = formation_client, accepted_task["task_id"]
    question = annotate(client, task_id, key="question", kind="question").json()
    other = annotate(client, task_id, key="another-question", kind="question").json()
    path = f"/api/v1/tasks/{task_id}/questions"
    first = client.get(path, params={"limit": 1}).json()
    assert [item["id"] for item in first["items"]] == [question["entry_id"]]
    assert first["next_cursor"]
    answer = annotate(
        client,
        task_id,
        key="answer",
        kind="answer",
        links={"question_entry_id": question["entry_id"]},
    )
    assert answer.status_code == 201
    assert [item["id"] for item in client.get(path).json()["items"]] == [other["entry_id"]]
    assert client.get(f"/api/v1/tasks/{uuid4()}/questions").status_code == 404
    nonquestion = annotate(
        client,
        task_id,
        key="bad-answer",
        kind="answer",
        links={"question_entry_id": accepted_task["entry_id"]},
    )
    assert nonquestion.status_code == 422
    missing = annotate(
        client,
        task_id,
        key="missing-correction",
        kind="correction",
        links={"supersedes_entry_id": str(uuid4())},
    )
    assert missing.status_code == 409
    unlinked = annotate(client, task_id, key="unlinked", kind="correction")
    assert unlinked.status_code == 422


def test_updates_cross_the_socket_in_order_and_completion_waits_for_delivery(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    import time
    from datetime import UTC, datetime

    from test_runtime_websocket import registration, wait_detail

    client, agents, task_id = formation_client, project_agents, UUID(accepted_task["task_id"])
    path = f"/api/v1/runtime/nodes/{agents.settings.node_id}/connection"
    with client.websocket_connect(path) as socket:
        socket.send_json(registration(agents))
        assert socket.receive_json()["type"] == "registered"
        initial = Dispatch.model_validate(socket.receive_json())
        socket.send_json(
            {
                "type": "delivery",
                "dispatch_id": str(initial.dispatch_id),
                "agent_id": str(initial.agent_id),
                "state": "started",
                "observed_at": datetime.now(UTC).isoformat(),
            }
        )
        wait_detail(client, f"/api/v1/tasks/{task_id}", "status", "in_progress")
        for number in (1, 2):
            assert (
                annotate(
                    client, task_id, key=f"input-{number}", comment=f"Input {number}"
                ).status_code
                == 201
            )
        first = Dispatch.model_validate(socket.receive_json())
        assert first.operation == "update" and first.payload.comment == "Input 1"
        with psycopg.connect(database) as connection:
            assert connection.execute(
                "SELECT first_sent_at FROM formation.dispatch WHERE operation='update' AND id<>%s",
                (first.dispatch_id,),
            ).fetchone() == (None,)
        waiting = finish(client, hosting_database, initial, "done")
        assert waiting.status_code == 409 and waiting.json()["code"] == "updates_pending"
        socket.send_json(
            {
                "type": "delivery",
                "dispatch_id": str(first.dispatch_id),
                "agent_id": str(first.agent_id),
                "state": "delivered",
                "observed_at": datetime.now(UTC).isoformat(),
            }
        )
        second = Dispatch.model_validate(socket.receive_json())
        assert second.operation == "update" and second.payload.comment == "Input 2"
        assert second.source_sequence > first.source_sequence
        socket.send_json(
            {
                "type": "delivery",
                "dispatch_id": str(second.dispatch_id),
                "agent_id": str(second.agent_id),
                "state": "delivered",
                "observed_at": datetime.now(UTC).isoformat(),
            }
        )
        for _ in range(150):
            with psycopg.connect(database) as connection:
                pending = connection.execute(
                    "SELECT count(*) FROM formation.dispatch "
                    "WHERE operation='update' AND state_id<>4"
                ).fetchone()[0]
            if not pending:
                break
            time.sleep(0.01)
        assert pending == 0
        completed = finish(client, hosting_database, initial, "done")
        assert completed.status_code == 201 and completed.json()["status"] == "done"


def test_update_that_misses_a_finished_turn_continues_the_same_phase_with_current_scope(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    from datetime import UTC, datetime

    from formation.task.execution import delivery
    from wingman_wire.protocol import Delivery

    client, agents, task_id = formation_client, project_agents, UUID(accepted_task["task_id"])
    initial = active(database, task_id)
    start(client, agents.settings.node_id, initial)
    changed = {"description": "Use the latest signed ledger, not the old draft."}
    response = annotate(
        client,
        task_id,
        key="amend",
        kind="scope_amendment",
        actor={"kind": "agent", "id": str(agents.manager)},
        amendment=changed,
    )
    assert response.status_code == 201
    stale = finish(client, hosting_database, initial, "done")
    assert stale.status_code == 409 and stale.json()["code"] == "updates_pending"
    with psycopg.connect(database) as connection:
        update = Dispatch.model_validate(
            connection.execute(
                "SELECT body FROM formation.dispatch WHERE operation='update'"
            ).fetchone()[0]
        )
    client.portal.call(
        delivery,
        client.app.state.database,
        agents.settings.node_id,
        Delivery(
            type="delivery",
            dispatch_id=update.dispatch_id,
            agent_id=update.agent_id,
            state="rejected",
            reason="target_finished",
            observed_at=datetime.now(UTC),
        ),
    )
    continued = active(database, task_id)
    assert continued.dispatch_id != initial.dispatch_id and continued.operation == "resume"
    assert continued.agent_id == initial.agent_id and continued.role == "assignee"
    assert continued.payload.description == changed["description"]
    assert any(entry.amendment for entry in continued.history)
    stale = finish(client, hosting_database, initial, "done")
    assert stale.status_code == 409 and stale.json()["code"] == "execution_mismatch"
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "in_progress"
    start(client, agents.settings.node_id, continued)
    assert finish(client, hosting_database, continued, "done").status_code == 201
    history = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert [entry["kind"] for entry in history] == [
        "created",
        "started",
        "scope_amendment",
        "progress",
        "started",
        "done",
    ]
