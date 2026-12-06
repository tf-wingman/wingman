"""Subscriptions retain ordered periods without becoming worker assignments."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from test_review_lifecycle import workers as workers
from test_task_annotation import annotate


def follow(client, task_id, agent_id, *, key, following=True, actor=None):
    return client.request(
        "PUT" if following else "DELETE",
        f"/api/v1/tasks/{task_id}/followers/{agent_id}",
        headers={"Idempotency-Key": key},
        json={"actor": actor or {"kind": "commander"}},
    )


def test_follow_unfollow_and_resubscribe_preserve_periods_and_task_history(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    with ThreadPoolExecutor(max_workers=5) as executor:
        responses = list(
            executor.map(lambda _: follow(client, task_id, agents.manager, key="follow"), range(5))
        )
    assert all(r.status_code == 200 for r in responses)
    assert all(r.json() == responses[0].json() for r in responses)
    assert responses[0].json() == {
        "task_id": task_id,
        "agent_id": str(agents.manager),
        "following": True,
    }
    assert follow(client, task_id, agents.manager, key="follow-again").status_code == 200
    assert annotate(client, task_id, key="comment").status_code == 201
    assert (
        follow(client, task_id, agents.manager, key="unfollow", following=False).status_code == 200
    )
    assert annotate(client, task_id, key="not-followed").status_code == 201
    assert follow(client, task_id, agents.manager, key="resubscribe").status_code == 200
    # Replaying an old accepted request never undoes a later subscription change.
    assert (
        follow(client, task_id, agents.manager, key="unfollow", following=False).status_code == 200
    )
    with psycopg.connect(database) as connection:
        rows = connection.execute(
            "SELECT after_sequence,through_sequence,deleted_at IS NULL "
            "FROM formation.task_follower ORDER BY created_at,id"
        ).fetchall()
        assert rows == [(1, 2, False), (3, None, True)]
        assert connection.execute("SELECT count(*) FROM formation.task_entry").fetchone() == (3,)
        assert connection.execute("SELECT count(*) FROM formation.worker_binding").fetchone() == (
            1,
        )
    for statement in (
        "DELETE FROM formation.task_follower",
        "UPDATE formation.task_follower SET after_sequence=2",
        "UPDATE formation.task_follower SET through_sequence=3 WHERE deleted_at IS NOT NULL",
    ):
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement)


def test_drone_follows_only_its_bound_task_and_unknown_agents_cannot_subscribe(
    formation_client, project_agents, accepted_task, workers, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    assert follow(client, task_id, agents.drone, key="assigned").status_code == 200
    wrong = follow(client, task_id, workers[1], key="unassigned")
    assert wrong.status_code == 409 and wrong.json()["code"] == "drone_task_mismatch"
    assert follow(client, task_id, uuid4(), key="unknown").status_code == 409
    assert follow(client, uuid4(), agents.manager, key="unknown-task").status_code == 404
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute(
            "INSERT INTO formation.task_follower (task_id,agent_id,after_sequence) "
            "VALUES (%s,%s,1)",
            (task_id, workers[1]),
        )


def test_following_rejects_a_fenced_node_and_invalid_actor(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task_id = formation_client, project_agents, accepted_task["task_id"]
    invalid = follow(
        client,
        task_id,
        agents.manager,
        key="bad-actor",
        actor={"kind": "agent", "id": str(uuid4())},
    )
    assert invalid.status_code == 409 and invalid.json()["code"] == "invalid_actor"
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.node SET spawning_fenced=true WHERE id=%s", (agents.settings.node_id,)
        )
    fenced = follow(client, task_id, agents.manager, key="fenced")
    assert fenced.status_code == 409 and fenced.json()["code"] == "node_fenced"
    assert follow(client, task_id, agents.manager, key="remove", following=False).status_code == 200
