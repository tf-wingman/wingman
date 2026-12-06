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
    answer = annotate(
        client,
        task_id,
        key="answer",
        kind="answer",
        links={"question_entry_id": question["entry_id"]},
    )
    assert answer.status_code == 201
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
