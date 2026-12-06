"""A foreign Task never enters a Drone's Conversation; identical accepted input exists once."""

import asyncio
from uuid import uuid4

import psycopg
import pytest
from hangar.task_delivery.admission import accept_initial
from wingman_wire.database import Database
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Dispatch


@pytest.fixture
def hosting_database(formation_client, project_agents):
    database = Database(project_agents.settings)
    formation_client.portal.call(database.open)
    try:
        yield database
    finally:
        formation_client.portal.call(database.pool.close)


def saved_dispatch(database):
    with psycopg.connect(database) as connection:
        return Dispatch.model_validate(
            connection.execute("SELECT body FROM formation.dispatch").fetchone()[0]
        )


def test_concurrent_accept_commits_exactly_one_input_turn_and_delivery(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, agents = formation_client, project_agents
    frame = saved_dispatch(database)

    async def concurrent():
        return await asyncio.gather(
            *(accept_initial(hosting_database, agents.settings, frame) for _ in range(8))
        )

    results = client.portal.call(concurrent)
    assert len({row["id"] for row in results}) == 1
    with psycopg.connect(database) as connection:
        entries = connection.execute(
            "SELECT text,task_id,dispatch_id,source_task_entry_id FROM hangar.conversation_entry"
        ).fetchall()
        assert len(entries) == 1
        prompt, task_id, dispatch_id, source_entry = entries[0]
        assert (
            task_id == frame.task_id
            and dispatch_id == frame.dispatch_id
            and source_entry == frame.source_entry_id
        )
        assert "Formation Task:" in prompt and "Review the opening balance." in prompt
        assert '"kind":"done"' in prompt
        assert connection.execute(
            "SELECT state_id,attempted_at FROM hangar.thread_turn"
        ).fetchone() == (1, None)
        assert connection.execute(
            "SELECT state_id,input_entry_id FROM hangar.task_delivery"
        ).fetchone() == (1, results[0]["input_entry_id"])
    changed = frame.model_copy(
        update={"payload": frame.payload.model_copy(update={"description": "Different input"})}
    )
    with pytest.raises(ApiError) as error:
        client.portal.call(accept_initial, hosting_database, agents.settings, changed)
    assert error.value.body.code == "dispatch_conflict"


def test_foreign_task_agent_or_changed_source_never_changes_conversation(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, agents = formation_client, project_agents
    frame = saved_dispatch(database)
    for update in [
        {"task_id": uuid4()},
        {"agent_id": agents.creator},
        {"source_entry_id": uuid4()},
    ]:
        with pytest.raises(ApiError):
            client.portal.call(
                accept_initial, hosting_database, agents.settings, frame.model_copy(update=update)
            )
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.conversation_entry").fetchone() == (
            0,
        )
        assert connection.execute("SELECT count(*) FROM hangar.thread_turn").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM hangar.task_delivery").fetchone() == (0,)
