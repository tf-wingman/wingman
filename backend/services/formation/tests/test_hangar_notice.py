"""Hangar accepts each authoritative notice once, before any provider effect."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from formation.task.execution import delivery
from hangar.agent_harness.runtime import AgentHarness
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.coding_agent_connector.types import TurnResult
from hangar.task_delivery.notice import accept_notice
from hangar.task_delivery.state import refresh
from test_task_annotation import annotate
from test_task_follower import follow
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Notice


def queued_notice(client, agents, task_id, database):
    assert follow(client, task_id, agents.manager, key="follow").status_code == 200
    assert (
        annotate(client, task_id, key="comment", comment="Review the new evidence.").status_code
        == 201
    )
    with psycopg.connect(database) as connection:
        return Notice.model_validate(
            connection.execute(
                "SELECT body FROM formation.task_notice ORDER BY created_at,id LIMIT 1"
            ).fetchone()[0]
        )


def test_duplicate_notice_has_one_exact_conversation_input_and_pending_turn(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, agents = formation_client, project_agents
    frame = queued_notice(client, agents, accepted_task["task_id"], database)

    def accept():
        return client.portal.call(accept_notice, hosting_database, agents.settings, frame)

    with ThreadPoolExecutor(max_workers=4) as executor:
        rows = list(executor.map(lambda _: accept(), range(4)))
    assert len({row["input_entry_id"] for row in rows}) == 1
    assert all(row["operation"] == "notice" and row["state_id"] == 1 for row in rows)
    with psycopg.connect(database) as connection:
        text, source_id, task_id = connection.execute(
            "SELECT text,source_task_entry_id,task_id FROM hangar.conversation_entry WHERE id=%s",
            (rows[0]["input_entry_id"],),
        ).fetchone()
        assert "Review the new evidence." in text
        assert source_id == frame.source_entry_id and task_id == frame.task_id
        assert connection.execute("SELECT count(*) FROM hangar.thread_turn").fetchone() == (1,)
        assert connection.execute("SELECT attempted_at FROM hangar.thread_turn").fetchone() == (
            None,
        )
        assert connection.execute("SELECT status_id FROM formation.task").fetchone() == (1,)
    changed = frame.model_copy(
        update={"payload": frame.payload.model_copy(update={"comment": "changed"})}
    )
    with pytest.raises(ApiError, match="dispatch_conflict"):
        client.portal.call(accept_notice, hosting_database, agents.settings, changed)


def test_forged_notice_and_busy_follower_leave_no_accepted_input(
    formation_client, project_agents, accepted_task, hosting_database, database
):
    client, agents = formation_client, project_agents
    frame = queued_notice(client, agents, accepted_task["task_id"], database)
    forged = frame.model_copy(update={"agent_id": agents.drone})
    with pytest.raises(ApiError, match="notice_mismatch"):
        client.portal.call(accept_notice, hosting_database, agents.settings, forged)
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=3 WHERE id=%s", (agents.manager,)
        )
    with pytest.raises(ApiError, match="follower_busy"):
        client.portal.call(accept_notice, hosting_database, agents.settings, frame)
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.task_delivery").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM hangar.thread_turn").fetchone() == (0,)
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s", (agents.manager,)
        )
    accepted = client.portal.call(accept_notice, hosting_database, agents.settings, frame)
    assert accepted["task_id"] == UUID(accepted_task["task_id"])


@pytest.mark.parametrize("failure", [None, "timeout", "safety"])
def test_follower_result_and_errors_stay_in_conversation_without_worker_or_chat_updates(
    formation_client,
    project_agents,
    accepted_task,
    hosting_database,
    database,
    monkeypatch,
    failure,
):
    client, agents = formation_client, project_agents
    frame = queued_notice(client, agents, accepted_task["task_id"], database)

    class Runtime:
        calls = 0

        async def bind(self, thread_ref, workspace, *, connector_id):
            return self, SimpleNamespace(thread_id=thread_ref)

        async def settings(self, session, **kwargs):
            return kwargs

        async def run_turn(self, session, prompt, dispatch_id, *, timeout, on_started):
            self.calls += 1
            on_started()
            if failure == "timeout":
                raise RequestTimeout("Uncertain response")
            return TurnResult(
                "Noted; no further action.",
                "end_turn",
                "notice-native-turn",
                None,
                safety_stop=failure == "safety",
            )

    async def no_automatic_chat(*args):
        raise AssertionError("A routine follower reply must not create a chat message")

    monkeypatch.setattr("hangar.agent_harness.runtime.enqueue_chat", no_automatic_chat)
    runtime = Runtime()
    harness = AgentHarness(hosting_database, agents.settings, runtime)
    stored = client.portal.call(accept_notice, hosting_database, agents.settings, frame)
    result = client.portal.call(harness.process, frame.dispatch_id)
    assert result["state"] == ("uncertain" if failure == "timeout" else "completed")
    assert result["delivery_operation"] == "notice"
    assert result["output"] and runtime.calls == 1
    assert client.portal.call(harness.process, frame.dispatch_id) == result
    assert runtime.calls == 1
    reports = client.portal.call(refresh, hosting_database, agents.settings.node_id)
    assert len(reports) == 1 and reports[0].state == (
        "uncertain" if failure == "timeout" else "delivered"
    )
    client.portal.call(delivery, client.app.state.database, agents.settings.node_id, reports[0])
    if failure != "timeout":
        assert client.portal.call(refresh, hosting_database, agents.settings.node_id) == []
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.task_entry").fetchone() == (2,)
        assert connection.execute("SELECT count(*) FROM hangar.task_outcome").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM hangar.outgoing_message").fetchone() == (0,)
        assert connection.execute("SELECT status_id FROM formation.task").fetchone() == (1,)
        assert connection.execute(
            "SELECT count(*) FROM hangar.conversation_entry WHERE dispatch_id=%s",
            (frame.dispatch_id,),
        ).fetchone() == (2,)
        assert connection.execute(
            "SELECT input_entry_id FROM hangar.task_delivery WHERE dispatch_id=%s",
            (frame.dispatch_id,),
        ).fetchone() == (stored["input_entry_id"],)
    client.portal.call(harness.close)
