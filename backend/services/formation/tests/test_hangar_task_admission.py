"""A foreign Task never enters a Drone's Conversation; identical accepted input exists once."""

import asyncio
from uuid import uuid4

import psycopg
import pytest
from hangar.task_delivery.admission import accept_start
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Dispatch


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
    settings = agents.settings.model_copy(
        update={
            "https_base": "https://worker.test/hangar/api/v1",
            "formation_url": "https://tasks.test/formation/api/v1",
            "file_store_url": "https://files.test/api/v1",
        }
    )

    async def concurrent():
        return await asyncio.gather(
            *(accept_start(hosting_database, settings, frame) for _ in range(8))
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
        assert "https://tasks.test/formation/api/v1/openapi.json" in prompt
        assert "https://worker.test/hangar/api/v1/openapi.json" in prompt
        assert "https://files.test/api/v1/openapi.json" in prompt
        assert "chat/outbox" not in prompt
        assert "Do not call Formation to submit this final outcome yourself" in prompt
        assert str(frame.agent_id) in prompt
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
        client.portal.call(accept_start, hosting_database, agents.settings, changed)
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
                accept_start, hosting_database, agents.settings, frame.model_copy(update=update)
            )
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.conversation_entry").fetchone() == (
            0,
        )
        assert connection.execute("SELECT count(*) FROM hangar.thread_turn").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM hangar.task_delivery").fetchone() == (0,)


@pytest.mark.parametrize("timeout", [False, True])
def test_task_turn_outcomes_keep_their_task_and_dispatch_lineage(
    formation_client, project_agents, accepted_task, hosting_database, database, timeout
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from hangar.agent_harness.runtime import AgentHarness
    from hangar.coding_agent_connector.jsonrpc import RequestTimeout
    from hangar.coding_agent_connector.opencode import TurnResult

    client, agents = formation_client, project_agents
    frame = saved_dispatch(database)
    client.portal.call(accept_start, hosting_database, agents.settings, frame)
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(
            return_value=TurnResult("Exact worker output", "end_turn", "message-1", None)
        ),
    )
    if timeout:
        provider.run_turn.side_effect = RequestTimeout("Lost confirmation")
    runtime = SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace())))
    worker = AgentHarness(hosting_database, agents.settings, runtime)
    result = client.portal.call(worker.process, frame.dispatch_id)
    assert result["state"] == ("uncertain" if timeout else "completed")
    with psycopg.connect(database) as connection:
        output = connection.execute(
            "SELECT task_id,dispatch_id,kind_id FROM hangar.conversation_entry WHERE id=%s",
            (result["output_entry_id"],),
        ).fetchone()
        assert output == (frame.task_id, frame.dispatch_id, 5 if timeout else 2)


def test_delivery_refresh_replays_committed_evidence_without_regressing_a_known_start(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    from hangar.task_delivery.state import refresh

    client, agents = formation_client, project_agents
    frame = saved_dispatch(database)
    accepted = client.portal.call(accept_start, hosting_database, agents.settings, frame)
    initial = client.portal.call(refresh, hosting_database, agents.settings.node_id)
    assert len(initial) == 1 and initial[0].state == "accepted"
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.thread_turn SET attempted_at=clock_timestamp(),"
            "started_at=clock_timestamp(),state_id=2 WHERE request_id=%s",
            (frame.dispatch_id,),
        )
    started = client.portal.call(refresh, hosting_database, agents.settings.node_id)
    assert (
        started[0].state == "started"
        and started[0].conversation_entry_id == accepted["input_entry_id"]
    )
    assert client.portal.call(refresh, hosting_database, agents.settings.node_id) == started
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.thread_turn SET state_id=4,error_code='timeout' WHERE request_id=%s",
            (frame.dispatch_id,),
        )
    assert client.portal.call(refresh, hosting_database, agents.settings.node_id) == started


def test_native_result_queues_exact_immutable_formation_request(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from hangar.agent_harness.runtime import AgentHarness
    from hangar.coding_agent_connector.opencode import TurnResult

    client, agents = formation_client, project_agents
    frame = saved_dispatch(database)
    client.portal.call(accept_start, hosting_database, agents.settings, frame)
    text = '{"kind":"done","payload":{"comment":"Exact native decision","attachments":[]}}'
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(return_value=TurnResult(text, "end_turn", "message-1", None)),
    )
    worker = AgentHarness(
        hosting_database,
        agents.settings,
        SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace()))),
    )
    result = client.portal.call(worker.process, frame.dispatch_id)
    assert result["state"] == "completed"
    with psycopg.connect(database) as connection:
        row = connection.execute(
            "SELECT conversation_entry_id,operation_key,body,state_id FROM hangar.task_outcome"
        ).fetchone()
        assert (
            row[0] == result["output_entry_id"]
            and row[1] == f"conversation-entry:{row[0]}"
            and row[3] == 1
        )
        assert row[2]["payload"] == {"comment": "Exact native decision", "attachments": []}
        assert row[2]["actor"] == {"kind": "agent", "id": str(agents.drone)}
        assert row[2]["conversation_ref"] == {
            "conversation_id": str(result["conversation_id"]),
            "entry_id": str(row[0]),
        }
        assert row[2]["start_dispatch_id"] == str(frame.dispatch_id)
        assert connection.execute(
            "SELECT text FROM hangar.conversation_entry WHERE id=%s", (row[0],)
        ).fetchone() == (text,)
    for statement in [
        "UPDATE hangar.task_outcome SET body='{}'",
        "DELETE FROM hangar.task_outcome",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement)
