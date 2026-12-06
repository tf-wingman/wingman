"""Ordinary connector errors append evidence without choosing a continuation policy."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import psycopg
import pytest
from hangar.agent_harness.runtime import AgentHarness
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.task_delivery.admission import accept_start
from hangar.task_delivery.outbox import TaskOutbox
from test_hangar_outbox import LostResponse, allow_retry
from test_review_lifecycle import active, start
from test_task_annotation import annotate


@pytest.mark.parametrize("known_start", [False, True])
@pytest.mark.parametrize("error_type", [RequestTimeout, RuntimeError])
def test_error_replays_once_without_changing_phase_or_resolving_uncertain_execution(
    formation_client,
    project_agents,
    accepted_task,
    hosting_database,
    database,
    known_start,
    error_type,
):
    client, agents = formation_client, project_agents
    task_id = UUID(accepted_task["task_id"])
    frame = active(database, task_id)
    client.portal.call(accept_start, hosting_database, agents.settings, frame)
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE formation.dispatch SET first_sent_at=clock_timestamp() WHERE id=%s",
            (frame.dispatch_id,),
        )

    async def native(*args, on_started=None, **kwargs):
        if known_start:
            on_started()
        await asyncio.sleep(0)
        raise error_type("Transport ended without a complete result")

    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(side_effect=native),
    )
    harness = AgentHarness(
        hosting_database,
        agents.settings,
        SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace()))),
    )
    result = client.portal.call(harness.process, frame.dispatch_id)
    assert result["state"] == "uncertain"
    if known_start:
        start(client, agents.settings.node_id, frame)
    assert annotate(client, task_id, key="pending-input").status_code == 201
    before = client.get(f"/api/v1/tasks/{task_id}").json()
    transport = LostResponse(client.app)
    outbox = TaskOutbox(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=transport,
    )
    assert client.portal.call(outbox.drain) == set()
    allow_retry(database)
    assert client.portal.call(outbox.drain) == set()
    assert transport.requests[0] == transport.requests[1]
    after = client.get(f"/api/v1/tasks/{task_id}").json()
    assert after["status"] == before["status"] == ("in_progress" if known_start else "created")
    assert after["sequence"] == before["sequence"] + 1
    assert active(database, task_id) == frame
    history = client.get(f"/api/v1/tasks/{task_id}/history").json()["items"]
    assert history[-1]["kind"] == "execution_error" and history[-1]["to_status"] == after["status"]
    assert sum(entry["kind"] == "execution_error" for entry in history) == 1
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT state_id,resolved_at FROM hangar.task_delivery WHERE dispatch_id=%s",
            (frame.dispatch_id,),
        ).fetchone() == (1, None)
        assert connection.execute("SELECT state_id FROM hangar.task_outcome").fetchone() == (2,)
        assert connection.execute(
            "SELECT count(*) FROM hangar.conversation_entry_in_task_entry"
        ).fetchone() == (1,)
    assert client.portal.call(harness.process, frame.dispatch_id) == result
    assert provider.run_turn.await_count == 1
