"""The database protects permanent Drone bindings and the fixed worker role combination."""

from uuid import uuid4

import psycopg
import pytest


def new_task(connection, agents, *, tested=False):
    return connection.execute(
        "INSERT INTO formation.task "
        "(project_id,creator_id,original_payload,effective_payload,testing_required) "
        "VALUES (%s,%s,'{}','{}',%s) RETURNING id",
        (agents.project_id, agents.creator, tested),
    ).fetchone()[0]


def binding(connection, agents, task):
    return connection.execute(
        "INSERT INTO formation.worker_binding (task_id,agent_id,node_id,agent_label,node_label) "
        "VALUES (%s,%s,%s,'Worker','owner@main') RETURNING id",
        (task, agents.drone, agents.settings.node_id),
    ).fetchone()[0]


def role(connection, task, bound, role_id):
    connection.execute(
        "INSERT INTO formation.task_role (task_id,worker_binding_id,role_id) VALUES (%s,%s,%s)",
        (task, bound, role_id),
    )


def create_project(client, agents):
    response = client.post(
        "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "project"}
    )
    assert response.status_code == 201, response.text


def test_missing_assignee_and_unpaired_optional_roles_rollback(
    formation_client, project_agents, database
):
    agents = project_agents
    create_project(formation_client, agents)
    for roles in [[], [1, 2], [1, 3]]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            task = new_task(connection, agents)
            bound = binding(connection, agents, task)
            for role_id in roles:
                role(connection, task, bound, role_id)
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.task").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM formation.worker_binding").fetchone() == (
            0,
        )


def test_one_drone_can_fill_three_immutable_roles_on_only_one_task(
    formation_client, project_agents, database
):
    agents = project_agents
    create_project(formation_client, agents)
    with psycopg.connect(database) as connection:
        task = new_task(connection, agents, tested=True)
        bound = binding(connection, agents, task)
        for role_id in [1, 2, 3]:
            role(connection, task, bound, role_id)
        entry = connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,to_status_id,payload) "
            "VALUES (%s,1,1,2,%s,1,'{}') RETURNING id",
            (task, agents.creator),
        ).fetchone()[0]
    with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(database) as connection:
        other = new_task(connection, agents)
        binding(connection, agents, other)
    for statement, value in [
        ("UPDATE formation.worker_binding SET agent_id=%s", uuid4()),
        ("DELETE FROM formation.task_role WHERE task_id=%s", task),
        ("DELETE FROM formation.task_entry WHERE id=%s", entry),
        ("UPDATE formation.task_entry SET payload=jsonb_build_object('changed',%s)", True),
        ("UPDATE formation.task SET creator_id=%s", agents.drone),
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement, (value,))
    with psycopg.connect(database) as connection:
        connection.execute("UPDATE formation.task SET status_id=9 WHERE id=%s", (task,))
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute("UPDATE formation.task SET status_id=2 WHERE id=%s", (task,))


def test_empty_tester_and_fixer_assignments_are_also_permanent(
    formation_client, project_agents, database
):
    agents = project_agents
    create_project(formation_client, agents)
    with psycopg.connect(database) as connection:
        task = new_task(connection, agents)
        bound = binding(connection, agents, task)
        role(connection, task, bound, 1)
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        role(connection, task, bound, 2)
        role(connection, task, bound, 3)
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute("UPDATE formation.task SET testing_required=true WHERE id=%s", (task,))
