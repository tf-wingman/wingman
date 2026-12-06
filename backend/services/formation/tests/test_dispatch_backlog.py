"""Pending dispatch survives transport loss and cannot bypass registration or admission."""

from uuid import uuid4

import psycopg
from formation.scheduling_dispatch.backlog import ready
from formation.scheduling_dispatch.registry import connect, register
from wingman_wire.protocol import Register


def test_dispatch_waits_for_complete_registration_then_replays_same_body(
    formation_client, project_agents, accepted_task, database
):
    client, agents, task = formation_client, project_agents, accepted_task
    db = client.app.state.database
    generation, _ = client.portal.call(connect, db, agents.settings.node_id)
    peers = {agents.settings.node_id: generation}
    assert client.portal.call(ready, db, peers, 1) == []
    frame = Register(
        type="register",
        node_id=agents.settings.node_id,
        cluster_id=agents.settings.cluster_id,
        protocol_major=1,
        registration_id=uuid4(),
        part=0,
        final=True,
        instances=[
            {
                "agent_id": agents.drone,
                "base_group": "drone",
                "status": "idle",
                "thread_state": "available",
            }
        ],
    )
    client.portal.call(register, db, agents.settings.node_id, generation, frame)
    assert client.portal.call(ready, db, peers, 0) == []
    first = client.portal.call(ready, db, peers, 1)
    assert len(first) == 1 and first[0][2]["dispatch_id"] == task["dispatch_id"]
    assert client.portal.call(ready, db, peers, 1) == []
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE formation.dispatch SET last_sent_at=clock_timestamp()-interval '3 seconds'"
        )
    # Existing admission remains reserved; a resend does not require another slot.
    assert client.portal.call(ready, db, peers, 0) == first
    assert client.get("/api/v1/tasks/" + task["task_id"]).json()["status"] == "created"
    replacement, _ = client.portal.call(connect, db, agents.settings.node_id)
    assert replacement != generation
    assert client.portal.call(ready, db, peers, 1) == []
