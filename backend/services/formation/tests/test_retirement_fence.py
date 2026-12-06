"""Formation's durable removal fence survives partial cleanup and excludes historical work."""

from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg
import pytest
from formation.scheduling_dispatch.backlog import ready
from formation.scheduling_dispatch.registry import connect, register
from hangar.agent_registry.spawning import SpawnRequest, reserve
from test_review_lifecycle import active, finish, start
from test_task_create import project, task_payload
from test_task_stop import command
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Register


@pytest.fixture
def secondary(formation_client, project_agents, hosting_database):
    client, agents = formation_client, project_agents
    settings = agents.settings.model_copy(
        update={
            "node_id": uuid4(),
            "node_role": "secondary",
            "ssh_host": "secondary",
        }
    )

    async def create():
        async with hosting_database.transaction() as connection:
            await connection.execute(
                "INSERT INTO hangar.node "
                "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
                "VALUES (%s,%s,'owner','secondary',2,'https://secondary/api/v1','secondary')",
                (settings.node_id, settings.cluster_id),
            )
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
            workers = []
            for index in range(2):
                worker = await reserve(
                    connection,
                    SpawnRequest(
                        actor={"kind": "commander"},
                        node_id=settings.node_id,
                        label=f"Secondary worker {index}",
                        **definition,
                        model="openai/gpt-6.1-terra",
                        effort="low",
                    ),
                    settings,
                )
                agent_id = worker["instance_id"]
                workers.append(agent_id)
                await connection.execute(
                    "INSERT INTO hangar.thread_binding "
                    "(instance_id,node_id,connector_id,provider_thread_ref) VALUES (%s,%s,1,%s)",
                    (agent_id, settings.node_id, f"secondary-thread-{index}"),
                )
                await connection.execute(
                    "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s", (agent_id,)
                )
        return workers

    workers = client.portal.call(create)
    project(client, agents)
    return SimpleNamespace(id=settings.node_id, workers=workers, operation=uuid4())


def local_fence(database, node_id, value):
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.node SET spawning_fenced=%s WHERE id=%s", (value, node_id)
        )


def route(secondary):
    return f"/api/v1/runtime/nodes/{secondary.id}/retirement-fences/{secondary.operation}"


def create_work(client, agents, secondary, index=0, **changes):
    return client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": f"task-{index}"},
        json=task_payload(agents) | {"assignee_id": str(secondary.workers[index])} | changes,
    )


def test_formation_fence_blocks_assignment_dispatch_and_registration_until_release(
    formation_client, project_agents, hosting_database, secondary, database
):
    client, agents, db = formation_client, project_agents, formation_client.app.state.database
    generation, _ = client.portal.call(connect, db, secondary.id)
    frame = Register(
        type="register",
        node_id=secondary.id,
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
            for agent in secondary.workers
        ],
    )
    client.portal.call(register, db, secondary.id, generation, frame)
    task = create_work(client, agents, secondary)
    assert task.status_code == 201
    missing_local = client.put(route(secondary), json={"membership_revision": 1})
    assert missing_local.status_code == 409 and missing_local.json()["code"] == "node_not_fenced"
    local_fence(database, secondary.id, True)
    fenced = client.put(route(secondary), json={"membership_revision": 1})
    assert fenced.status_code == 200, fenced.text
    assert fenced.json()["state"] == "fenced"
    assert {b["kind"] for b in fenced.json()["blockers"]} == {"task", "dispatch"}
    assert client.put(route(secondary), json={"membership_revision": 1}).json() == fenced.json()
    assert client.put(route(secondary), json={"membership_revision": 2}).status_code == 409
    # An interrupted cleanup of Hangar's fence cannot bypass Formation's own fence.
    local_fence(database, secondary.id, False)
    assert create_work(client, agents, secondary, 1).json()["code"] == "node_fenced"
    assert client.portal.call(ready, db, {secondary.id: generation}, 100) == []
    for call, arguments in [
        (connect, (db, secondary.id)),
        (register, (db, secondary.id, generation, frame)),
    ]:
        with pytest.raises(ApiError, match="Formation fenced"):
            client.portal.call(call, *arguments)
    assert client.post(route(secondary) + "/commit").json()["code"] == "node_not_retired"
    released = client.delete(route(secondary))
    assert released.status_code == 200 and released.json()["state"] == "released"
    assert client.delete(route(secondary)).json() == released.json()
    assert client.put(route(secondary), json={"membership_revision": 1}).json() == released.json()
    assert len(client.portal.call(ready, db, {secondary.id: generation}, 100)) == 1
    assert create_work(client, agents, secondary, 1).status_code == 201
    client.portal.call(connect, db, secondary.id)


def test_completed_assignee_does_not_block_removal_while_review_continues_elsewhere(
    formation_client, project_agents, hosting_database, secondary, database
):
    client, agents = formation_client, project_agents
    created = create_work(
        client,
        agents,
        secondary,
        tester_id=str(agents.drone),
        fixer_id=str(agents.drone),
    )
    assert created.status_code == 201, created.text
    task_id = UUID(created.json()["task_id"])
    frame = active(database, task_id)
    start(client, secondary.id, frame)
    assert finish(client, hosting_database, frame, "submitted").status_code == 201
    assert active(database, task_id).agent_id == agents.drone
    local_fence(database, secondary.id, True)
    fenced = client.put(route(secondary), json={"membership_revision": 1})
    assert fenced.status_code == 200 and fenced.json()["blockers"] == []
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.node SET deleted_at=clock_timestamp() WHERE id=%s", (secondary.id,)
        )
    committed = client.post(route(secondary) + "/commit")
    assert committed.status_code == 200 and committed.json()["state"] == "committed"
    assert client.post(route(secondary) + "/commit").json() == committed.json()
    assert client.delete(route(secondary)).json() == committed.json()
    assert client.put(route(secondary), json={"membership_revision": 1}).json() == committed.json()
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute("UPDATE formation.retirement_fence SET state_id=2")


def test_a_terminal_task_with_unconfirmed_execution_stop_still_blocks_removal(
    formation_client, project_agents, hosting_database, secondary, database
):
    client, agents = formation_client, project_agents
    task = create_work(client, agents, secondary)
    task_id = UUID(task.json()["task_id"])
    start(client, secondary.id, active(database, task_id))
    assert command(client, task_id, "cancellations", key="cancel").status_code == 201
    local_fence(database, secondary.id, True)
    fenced = client.put(route(secondary), json={"membership_revision": 1})
    assert fenced.status_code == 200 and [b["kind"] for b in fenced.json()["blockers"]] == ["stop"]
    main = f"/api/v1/runtime/nodes/{agents.settings.node_id}/retirement-fences/{uuid4()}"
    protected = client.put(main, json={"membership_revision": 1})
    assert protected.status_code == 409 and protected.json()["code"] == "protected_main"
