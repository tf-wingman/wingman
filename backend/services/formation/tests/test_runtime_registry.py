"""Registry fragments cannot expose partial membership or overwrite a newer connection."""

from uuid import uuid4

import psycopg
import pytest
from formation.scheduling_dispatch.registry import connect, disconnect, register
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Register


def batch(agents, registration_id, part, final, instances):
    return Register(
        type="register",
        node_id=agents.settings.node_id,
        cluster_id=agents.settings.cluster_id,
        protocol_major=1,
        registration_id=registration_id,
        part=part,
        final=final,
        instances=[
            {
                "agent_id": agent_id,
                "base_group": group,
                "status": "idle",
                "thread_state": "available",
            }
            for agent_id, group in instances
        ],
    )


def open_connection(client, agents):
    return client.portal.call(connect, client.app.state.database, agents.settings.node_id)[0]


def apply(client, agents, generation, frame):
    return client.portal.call(
        register, client.app.state.database, agents.settings.node_id, generation, frame
    )


def test_partial_snapshot_is_invisible_and_complete_retry_is_idempotent(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    generation = open_connection(client, agents)
    registration = uuid4()
    last = batch(agents, registration, 1, True, [(agents.drone, "drone")])
    assert apply(client, agents, generation, last) is None
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM formation.registered_instance"
        ).fetchone() == (0,)
    first = batch(
        agents,
        registration,
        0,
        False,
        [(agents.creator, "coordinator"), (agents.manager, "project_manager")],
    )
    accepted = apply(client, agents, generation, first)
    assert accepted.accepted_count == 3 and accepted.generation == generation
    assert apply(client, agents, generation, last) == accepted
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM formation.registered_instance WHERE deleted_at IS NULL"
        ).fetchone() == (3,)
    changed = last.model_copy(update={"instances": []})
    with pytest.raises(ApiError) as error:
        apply(client, agents, generation, changed)
    assert error.value.body.code == "registration_conflict"


def test_new_connection_fences_old_registration_and_disconnect(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    old = open_connection(client, agents)
    current = open_connection(client, agents)
    frame = batch(agents, uuid4(), 0, True, [(agents.drone, "drone")])
    with pytest.raises(ApiError) as error:
        apply(client, agents, old, frame)
    assert error.value.body.code == "connection_replaced"
    client.portal.call(disconnect, client.app.state.database, agents.settings.node_id, old)
    assert apply(client, agents, current, frame).accepted_count == 1
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT generation,disconnected_at FROM formation.runtime_node"
        ).fetchone() == (current, None)


def test_new_snapshot_cannot_be_replaced_by_late_older_fragments(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    generation = open_connection(client, agents)
    old = uuid4()
    assert (
        apply(client, agents, generation, batch(agents, old, 0, False, [(agents.drone, "drone")]))
        is None
    )
    latest = batch(agents, uuid4(), 0, True, [(agents.creator, "coordinator")])
    assert apply(client, agents, generation, latest).accepted_count == 1
    with pytest.raises(ApiError) as error:
        apply(client, agents, generation, batch(agents, old, 1, True, []))
    assert error.value.body.code == "registration_replaced"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT agent_id FROM formation.registered_instance WHERE deleted_at IS NULL"
        ).fetchall() == [(agents.creator,)]


def test_snapshot_rejects_wrong_identity_without_exposing_instances(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    generation = open_connection(client, agents)
    for items in [[(uuid4(), "drone")], [(agents.drone, "coordinator")]]:
        with pytest.raises(ApiError) as error:
            apply(client, agents, generation, batch(agents, uuid4(), 0, True, items))
        assert error.value.body.code == "registration_mismatch"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM formation.registered_instance"
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT count(*) FROM formation.registration_batch"
        ).fetchone() == (0,)
