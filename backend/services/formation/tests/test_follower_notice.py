"""Committed Task events produce ordered, replayable notices without worker transitions."""

import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from formation.scheduling_dispatch import notices, registry
from formation.scheduling_dispatch.retirement import blockers
from formation.task.execution import delivery
from test_review_lifecycle import active, start
from test_runtime_websocket import registration
from test_task_annotation import annotate
from test_task_follower import follow
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Delivery, Notice, Register


def registered(client, agents):
    db = client.app.state.database
    generation, _ = client.portal.call(registry.connect, db, agents.settings.node_id)
    body = registration(agents)
    body["instances"].append(
        {
            "agent_id": str(agents.manager),
            "base_group": "project_manager",
            "status": "idle",
            "thread_state": "available",
        }
    )
    client.portal.call(
        registry.register, db, agents.settings.node_id, generation, Register.model_validate(body)
    )
    return {agents.settings.node_id: generation}


def report(frame, state="delivered", **kwargs):
    return Delivery(
        type="delivery",
        dispatch_id=frame.dispatch_id,
        agent_id=frame.agent_id,
        state=state,
        observed_at=datetime.now(UTC),
        **kwargs,
    )


def test_notices_keep_exact_sources_suppress_worker_duplicates_and_own_echoes(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    for agent in (agents.manager, agents.drone):
        assert follow(client, task_id, agent, key=str(agent)).status_code == 200
    current = active(database, UUID(task_id))
    start(client, agents.settings.node_id, current)
    response = annotate(client, task_id, key="input", comment="Keep the signed source.")
    assert response.status_code == 201
    own = annotate(
        client, task_id, key="pm-note", actor={"kind": "agent", "id": str(agents.manager)}
    )
    assert own.status_code == 201
    with psycopg.connect(database) as connection:
        rows = connection.execute(
            "SELECT agent_id,source_sequence,body FROM formation.task_notice "
            "ORDER BY source_sequence"
        ).fetchall()
        assert [(row[0], row[1]) for row in rows] == [(agents.manager, 2), (agents.manager, 3)]
        first = Notice.model_validate(rows[1][2])
        assert str(first.source_entry_id) == response.json()["entry_id"]
        assert json.loads(first.payload.comment) == {
            "kind": "comment",
            "status": "in_progress",
            "comment": "Keep the signed source.",
            "links": {},
            "amendment": None,
        }
        assert first.payload.attachments == []
    assert client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "in_progress"


def test_notice_waits_for_registration_replays_exactly_and_never_changes_task_status(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    db = client.app.state.database
    assert follow(client, task_id, agents.manager, key="follow").status_code == 200
    for index in range(2):
        assert annotate(client, task_id, key=f"comment-{index}").status_code == 201
    assert client.portal.call(notices.ready, db, {}) == []
    peers = registered(client, agents)
    first = client.portal.call(notices.ready, db, peers)
    assert len(first) == 1
    frame = Notice.model_validate(first[0][2])
    assert frame.source_sequence == 2
    assert client.portal.call(notices.ready, db, peers) == []
    # Unfollowing only stops future updates; already accepted delivery stays durable.
    assert (
        follow(client, task_id, agents.manager, key="unfollow", following=False).status_code == 200
    )
    assert annotate(client, task_id, key="after-unfollow").status_code == 201
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE formation.task_notice SET last_sent_at=now()-interval '3 seconds'"
        )
    assert client.portal.call(notices.ready, db, peers) == first
    before = client.get(f"/api/v1/tasks/{task_id}").json()
    for state in ("accepted", "started", "delivered", "accepted"):
        client.portal.call(
            delivery,
            db,
            agents.settings.node_id,
            report(frame, state),
            peers[agents.settings.node_id],
        )
    assert client.get(f"/api/v1/tasks/{task_id}").json() == before
    second = client.portal.call(notices.ready, db, peers)
    assert len(second) == 1 and second[0][2]["source_sequence"] == 3

    async def pending():
        async with db.transaction() as connection:
            return await blockers(connection, agents.settings.node_id)

    assert any(row["kind"] == "notice" for row in client.portal.call(pending))
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.task_notice").fetchone() == (2,)
        assert connection.execute(
            "SELECT state_id FROM formation.task_notice WHERE id=%s", (frame.dispatch_id,)
        ).fetchone() == (4,)


def test_notice_uncertainty_blocks_later_delivery_and_wrong_agent_cannot_ack(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    db = client.app.state.database
    assert follow(client, task_id, agents.manager, key="follow").status_code == 200
    for index in range(2):
        assert annotate(client, task_id, key=f"comment-{index}").status_code == 201
    peers = registered(client, agents)
    first = Notice.model_validate(client.portal.call(notices.ready, db, peers)[0][2])
    wrong = report(first).model_copy(update={"agent_id": agents.drone})
    with pytest.raises(ApiError, match="notice_target_mismatch"):
        client.portal.call(delivery, db, agents.settings.node_id, wrong)
    client.portal.call(delivery, db, agents.settings.node_id, report(first, "uncertain"))
    client.portal.call(delivery, db, agents.settings.node_id, report(first, "accepted"))
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE formation.task_notice SET last_sent_at=now()-interval '3 seconds'"
        )
        assert connection.execute(
            "SELECT state_id FROM formation.task_notice WHERE id=%s", (first.dispatch_id,)
        ).fetchone() == (5,)
    assert client.portal.call(notices.ready, db, peers) == []
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute("UPDATE formation.task_notice SET agent_id=%s", (uuid4(),))


def test_task_sequence_wins_when_a_later_append_transaction_started_earlier(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    assert follow(client, task_id, agents.manager, key="follow").status_code == 200
    with psycopg.connect(database) as early:
        early.execute("SELECT now()")  # The receipt transaction began before it acquired the Task.
        assert annotate(client, task_id, key="accepted-first").status_code == 201
        early.execute("SELECT id FROM formation.task WHERE id=%s FOR UPDATE", (task_id,))
        early.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,to_status_id,payload) "
            'VALUES (%s,3,11,1,1,\'{"comment":"Accepted later","attachments":[]}\')',
            (task_id,),
        )
        early.execute("UPDATE formation.task SET latest_sequence=3 WHERE id=%s", (task_id,))
    peers = registered(client, agents)
    outgoing = client.portal.call(notices.ready, client.app.state.database, peers)
    assert len(outgoing) == 1 and outgoing[0][2]["source_sequence"] == 2
