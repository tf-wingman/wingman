"""Structured provider safety stops end every role without waiting for ordinary updates."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psycopg
import pytest
from formation.task.execution import delivery
from hangar.agent_harness.runtime import AgentHarness
from hangar.coding_agent_connector.types import TurnResult
from hangar.task_delivery.admission import accept_start
from hangar.task_delivery.outbox import TaskOutbox
from test_hangar_outbox import LostResponse, allow_retry
from test_review_lifecycle import active, create_tested, finish, start
from test_review_lifecycle import workers as workers
from test_task_annotation import annotate
from test_task_stop import command
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Delivery


@pytest.mark.parametrize("role", ["assignee", "tester", "fixer"])
@pytest.mark.parametrize("interruption", [None, "stop", "catchup"])
def test_native_safety_blocks_the_whole_task_and_replays_without_another_turn(
    formation_client, project_agents, hosting_database, workers, database, role, interruption
):
    from hangar.task_delivery.stopping import StopController
    from wingman_wire.protocol import Stop

    client, agents = formation_client, project_agents
    task_id, _ = create_tested(client, agents, *workers)
    initial = active(database, task_id)
    if role != "assignee":
        start(client, agents.settings.node_id, initial)
        submitted = finish(client, hosting_database, initial, "submitted")
    if role == "fixer":
        tester = active(database, task_id)
        start(client, agents.settings.node_id, tester)
        assert (
            finish(
                client,
                hosting_database,
                tester,
                "findings_submitted",
                links={"evaluated_submission_id": submitted.json()["entry_id"]},
            ).status_code
            == 201
        )
    frame = active(database, task_id)
    client.portal.call(accept_start, hosting_database, agents.settings, frame)
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(
            return_value=TurnResult(
                "Provider content filter interrupted this turn.",
                "refusal",
                "safety-result",
                None,
                safety_stop=True,
            )
        ),
    )
    harness = AgentHarness(
        hosting_database,
        agents.settings,
        SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace()))),
    )
    result = client.portal.call(harness.process, frame.dispatch_id)
    assert result["state"] == "completed" and result["error_code"] == "provider_safety_stop"
    # No ordinary WSS start acknowledgement has arrived yet. The native safety
    # result itself is conclusive; it must not wait behind steering or start a new turn.
    if interruption == "catchup":
        start(client, agents.settings.node_id, frame)
    appended = annotate(client, task_id, key="pending-input")
    assert appended.status_code == 201
    if interruption == "stop":
        with psycopg.connect(database) as connection:
            connection.execute(
                "UPDATE formation.dispatch SET first_sent_at=clock_timestamp() WHERE id=%s",
                (frame.dispatch_id,),
            )
        assert command(client, task_id, "stops", key="stop").status_code == 201
        with psycopg.connect(database) as connection:
            stop_frame = Stop.model_validate(
                connection.execute(
                    "SELECT body FROM formation.task_stop WHERE body IS NOT NULL"
                ).fetchone()[0]
            )
        controller = StopController(hosting_database, agents.settings, harness)
        assert client.portal.call(controller.accept, stop_frame).state == "confirmed"
    if interruption == "catchup":
        with psycopg.connect(database) as connection:
            update_id = connection.execute(
                "SELECT id FROM formation.dispatch WHERE task_id=%s AND operation='update'",
                (task_id,),
            ).fetchone()[0]
        client.portal.call(
            delivery,
            client.app.state.database,
            agents.settings.node_id,
            Delivery(
                type="delivery",
                dispatch_id=update_id,
                agent_id=frame.agent_id,
                state="rejected",
                observed_at=datetime.now(UTC),
                reason="target_finished",
            ),
        )
        continued = active(database, task_id)
        assert continued.operation == "resume" and continued.dispatch_id != frame.dispatch_id
        with pytest.raises(ApiError, match="confirmed provider safety"):
            client.portal.call(accept_start, hosting_database, agents.settings, continued)
    transport = LostResponse(client.app)
    outbox = TaskOutbox(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=transport,
    )
    assert client.portal.call(outbox.drain) == set()
    route = f"/api/v1/tasks/{task_id}"
    assert client.get(route).json()["status"] == "blocked"
    allow_retry(database)
    assert client.portal.call(outbox.drain) == set()
    assert transport.requests[0] == transport.requests[1]
    history = client.get(route + "/history").json()["items"]
    assert sum(entry["kind"] == "provider_safety_stop" for entry in history) == 1
    assert history[-1]["to_status"] == "blocked"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM formation.dispatch WHERE task_id=%s AND state_id NOT IN (4,7)",
            (task_id,),
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT k.code,e.text FROM hangar.conversation_entry e "
            "JOIN hangar.conversation_entry_kind k ON k.id=e.kind_id WHERE e.id=%s",
            (result["output_entry_id"],),
        ).fetchone() == ("safety_error", "Provider content filter interrupted this turn.")
        assert connection.execute(
            "SELECT count(*) FROM hangar.thread_loss l "
            "JOIN hangar.thread_binding b ON b.id=l.thread_binding_id WHERE b.instance_id=%s",
            (frame.agent_id,),
        ).fetchone() == (0,)
    assert client.portal.call(harness.process, frame.dispatch_id) == result
    assert provider.run_turn.await_count == 1
    for operation in ("stops", "cancellations"):
        assert command(client, task_id, operation, key=f"later-{operation}").status_code == 409
    resumed = command(
        client,
        task_id,
        "resumptions",
        key="resume",
        interruption_entry_id=history[-1]["id"],
    )
    assert resumed.status_code == 409
