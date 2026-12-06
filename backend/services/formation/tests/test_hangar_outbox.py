"""Lost HTTP responses replay one stored outcome and attach one accepted Task entry."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import psycopg
import pytest
from formation.task.execution import delivery
from hangar.agent_harness.runtime import AgentHarness
from hangar.coding_agent_connector.opencode import TurnResult
from hangar.task_delivery.admission import accept_initial
from hangar.task_delivery.outbox import TaskOutbox
from hangar.task_delivery.state import refresh
from wingman_wire.protocol import Dispatch


@pytest.fixture
def native_outcome(formation_client, project_agents, accepted_task, hosting_database, database):
    client, agents = formation_client, project_agents
    with psycopg.connect(database) as connection:
        frame = Dispatch.model_validate(
            connection.execute("SELECT body FROM formation.dispatch").fetchone()[0]
        )
    client.portal.call(accept_initial, hosting_database, agents.settings, frame)
    text = '{"kind":"done","payload":{"comment":"Exact result","attachments":[]}}'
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
    reports = client.portal.call(refresh, hosting_database, agents.settings.node_id)
    assert len(reports) == 1 and reports[0].state == "started"
    return SimpleNamespace(frame=frame, provider=provider, result=result, report=reports[0])


class LostResponse(httpx.AsyncBaseTransport):
    def __init__(self, app):
        self.inner = httpx.ASGITransport(app)
        self.lost = False
        self.requests = []

    async def handle_async_request(self, request):
        response = await self.inner.handle_async_request(request)
        if request.method == "POST":
            self.requests.append((request.headers["idempotency-key"], request.content))
            if not self.lost:
                self.lost = True
                await response.aread()
                await response.aclose()
                raise httpx.ReadError("Response lost after Formation committed", request=request)
        return response


def allow_retry(database):
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.task_outcome SET last_attempt_at=clock_timestamp()-interval '3 seconds'"
        )


def test_commit_then_disconnect_replays_exact_request_and_links_once(
    formation_client, project_agents, hosting_database, native_outcome, database
):
    client, agents, native = formation_client, project_agents, native_outcome
    client.portal.call(delivery, client.app.state.database, agents.settings.node_id, native.report)
    transport = LostResponse(client.app)
    outbox = TaskOutbox(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=transport,
    )
    assert client.portal.call(outbox.drain) == set()
    assert client.get("/api/v1/tasks/" + str(native.frame.task_id)).json()["status"] == "done"
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT state_id FROM hangar.task_outcome").fetchone() == (1,)
    allow_retry(database)
    assert client.portal.call(outbox.drain) == set()
    assert len(transport.requests) == 2 and transport.requests[0] == transport.requests[1]
    with psycopg.connect(database) as connection:
        accepted = connection.execute(
            "SELECT state_id,formation_entry_id FROM hangar.task_outcome"
        ).fetchone()
        linked = connection.execute(
            "SELECT conversation_entry_id,task_entry_id "
            "FROM hangar.conversation_entry_in_task_entry"
        ).fetchone()
        assert accepted[0] == 2 and linked == (native.result["output_entry_id"], accepted[1])
        assert connection.execute(
            "SELECT count(*) FROM formation.task_entry WHERE kind_id=6"
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT resolved_at IS NOT NULL FROM hangar.task_delivery"
        ).fetchone() == (True,)
    assert native.provider.run_turn.await_count == 1


def test_early_outcome_requests_start_replay_and_then_accepts_without_new_native_turn(
    formation_client, project_agents, hosting_database, native_outcome, database
):
    client, agents, native = formation_client, project_agents, native_outcome
    outbox = TaskOutbox(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=httpx.ASGITransport(client.app),
    )
    assert client.portal.call(outbox.drain) == {native.frame.dispatch_id}
    assert client.get("/api/v1/tasks/" + str(native.frame.task_id)).json()["status"] == "created"
    client.portal.call(delivery, client.app.state.database, agents.settings.node_id, native.report)
    allow_retry(database)
    assert client.portal.call(outbox.drain) == set()
    assert client.get("/api/v1/tasks/" + str(native.frame.task_id)).json()["status"] == "done"
    assert native.provider.run_turn.await_count == 1
