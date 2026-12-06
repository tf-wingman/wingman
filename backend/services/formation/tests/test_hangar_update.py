"""Steering reaches the exact native turn once, or remains explicitly unconfirmed."""

import asyncio
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import psycopg
import pytest
from formation.task.execution import delivery
from hangar.agent_harness.runtime import AgentHarness
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.coding_agent_connector.types import SteeringResult, TurnResult
from hangar.task_delivery.admission import accept_start
from hangar.task_delivery.outbox import TaskOutbox
from hangar.task_delivery.state import refresh
from hangar.task_delivery.updates import UpdateController
from test_attached_input import attached_task as attached_task
from test_review_lifecycle import active
from test_task_annotation import annotate
from wingman_wire.protocol import Dispatch


@pytest.fixture
def updating(formation_client, project_agents, hosting_database, database, request):
    client, agents = formation_client, project_agents
    file_fixture = None
    if getattr(request, "param", None) == "files":
        file_fixture = request.getfixturevalue("attached_task")
        source, settings, files = file_fixture.frame, file_fixture.settings, file_fixture.cache
    else:
        accepted_task = request.getfixturevalue("accepted_task")
        source = active(database, UUID(accepted_task["task_id"]))
        settings, files = agents.settings, None
    release, running = asyncio.Event(), threading.Event()
    received = []

    async def work(session, prompt, dispatch_id, **kwargs):
        kwargs["on_started"]()
        running.set()
        await release.wait()
        return TurnResult(
            json.dumps(
                {
                    "kind": "done",
                    "payload": {
                        "comment": "Completed with accepted input",
                        "attachments": [],
                    },
                }
            ),
            "end_turn",
            "native-result",
            None,
        )

    async def steer(session, prompt, dispatch_id):
        assert dispatch_id == str(source.dispatch_id)
        received.append(prompt[0]["text"])
        return SteeringResult("delivered")

    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(side_effect=work),
        steer=AsyncMock(side_effect=steer),
        interrupt=AsyncMock(side_effect=lambda *args: release.set()),
    )
    runtime = SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace())))
    harness = AgentHarness(hosting_database, settings, runtime, files=files)
    controller = UpdateController(hosting_database, settings, harness, files=files)
    outbox = TaskOutbox(
        hosting_database,
        settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=httpx.ASGITransport(client.app),
    )

    async def initial():
        return await accept_start(hosting_database, settings, source, files=files)

    client.portal.call(initial)
    future = client.portal.start_task_soon(harness.process, source.dispatch_id)
    assert running.wait(3)
    for _ in range(150):
        if client.portal.call(harness.current, source.dispatch_id)["state"] == "running":
            break
        time.sleep(0.01)
    reports = client.portal.call(refresh, hosting_database, agents.settings.node_id)
    client.portal.call(delivery, client.app.state.database, agents.settings.node_id, reports[0])

    def input_frame(*, amendment=None, attachments=None):
        metadata = {}
        if attachments is not None:
            metadata["payload"] = {"comment": "Use revised input", "attachments": attachments}
        if amendment:
            metadata |= {
                "actor": {"kind": "agent", "id": str(agents.manager)},
                "kind": "scope_amendment",
                "amendment": amendment,
            }
        result = annotate(
            client, source.task_id, key="input", comment="Use revised input", **metadata
        )
        assert result.status_code == 201, result.text
        with psycopg.connect(database) as connection:
            return Dispatch.model_validate(
                connection.execute(
                    "SELECT body FROM formation.dispatch WHERE operation='update'"
                ).fetchone()[0]
            )

    try:
        yield SimpleNamespace(
            client=client,
            agents=agents,
            db=hosting_database,
            database=database,
            harness=harness,
            controller=controller,
            outbox=outbox,
            provider=provider,
            source=source,
            future=future,
            release=release,
            received=received,
            input_frame=input_frame,
            file_fixture=file_fixture,
        )
    finally:
        client.portal.call(release.set)
        future.result(timeout=5)
        client.portal.call(controller.close)
        client.portal.call(harness.close)


def test_same_update_creates_one_input_and_one_native_steering_effect(updating):
    case = updating
    frame = case.input_frame()

    async def concurrent():
        return await asyncio.gather(*(case.controller.accept(frame) for _ in range(6)))

    accepted = case.client.portal.call(concurrent)
    assert len({row["input_entry_id"] for row in accepted}) == 1
    result = case.client.portal.call(case.controller.process, frame.dispatch_id)
    assert result["state_id"] == 3
    replay = case.client.portal.call(case.controller.process, frame.dispatch_id)
    assert {key: replay[key] for key in result} == result
    assert case.provider.steer.await_count == 1 and "Use revised input" in case.received[0]
    reports = case.client.portal.call(case.controller.reports)
    assert len(reports) == 1 and reports[0].state == "delivered"
    case.client.portal.call(
        delivery, case.client.app.state.database, case.agents.settings.node_id, reports[0]
    )
    assert case.client.portal.call(case.controller.reports) == []
    case.client.portal.call(case.release.set)
    assert case.future.result(timeout=5)["state"] == "completed"
    case.client.portal.call(refresh, case.db, case.agents.settings.node_id)
    case.client.portal.call(case.outbox.drain)
    assert case.client.get(f"/api/v1/tasks/{frame.task_id}").json()["status"] == "done"
    with psycopg.connect(case.database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.thread_turn").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM hangar.conversation_entry").fetchone() == (
            3,
        )


def test_lost_steering_reply_is_not_resent_and_cannot_allow_completion(updating):
    case = updating
    frame = case.input_frame()
    case.client.portal.call(case.controller.accept, frame)
    case.provider.steer.side_effect = RequestTimeout("Steering may already have taken effect")
    result = case.client.portal.call(case.controller.process, frame.dispatch_id)
    assert result["state_id"] == 4
    assert case.client.portal.call(case.controller.process, frame.dispatch_id)["state_id"] == 4
    assert case.provider.steer.await_count == 1
    reports = case.client.portal.call(case.controller.reports)
    case.client.portal.call(
        delivery, case.client.app.state.database, case.agents.settings.node_id, reports[0]
    )
    case.client.portal.call(case.release.set)
    case.future.result(timeout=5)
    case.client.portal.call(refresh, case.db, case.agents.settings.node_id)
    case.client.portal.call(case.outbox.drain)
    assert case.client.get(f"/api/v1/tasks/{frame.task_id}").json()["status"] == "in_progress"
    with psycopg.connect(case.database) as connection:
        assert connection.execute(
            "SELECT state_id,error_code FROM hangar.task_outcome"
        ).fetchone() == (1, "waiting_for_updates")


def test_missed_input_continues_the_same_thread_before_task_completion(updating):
    case = updating
    case.client.portal.call(case.release.set)
    case.future.result(timeout=5)
    frame = case.input_frame(amendment={"description": "Use the latest signed ledger."})
    case.client.portal.call(case.controller.accept, frame)
    assert (
        case.client.portal.call(case.controller.process, frame.dispatch_id)["reason"]
        == "target_finished"
    )
    assert case.provider.steer.await_count == 0
    reports = case.client.portal.call(case.controller.reports)
    case.client.portal.call(
        delivery, case.client.app.state.database, case.agents.settings.node_id, reports[0]
    )
    continued = active(case.database, frame.task_id)
    assert continued.dispatch_id != case.source.dispatch_id and continued.operation == "resume"
    case.client.portal.call(refresh, case.db, case.agents.settings.node_id)
    case.client.portal.call(case.outbox.drain)
    case.client.portal.call(accept_start, case.db, case.agents.settings, continued)
    case.provider.run_turn.side_effect = None
    case.provider.run_turn.return_value = TurnResult(
        json.dumps(
            {
                "kind": "done",
                "payload": {
                    "comment": "Completed against the latest ledger",
                    "attachments": [],
                },
            }
        ),
        "end_turn",
        "second-native-result",
        None,
    )
    assert (
        case.client.portal.call(case.harness.process, continued.dispatch_id)["state"] == "completed"
    )
    assert "Use the latest signed ledger." in case.provider.run_turn.await_args.args[1][0]["text"]
    reports = case.client.portal.call(refresh, case.db, case.agents.settings.node_id)
    for report in reports:
        case.client.portal.call(
            delivery, case.client.app.state.database, case.agents.settings.node_id, report
        )
    case.client.portal.call(case.outbox.drain)
    assert case.client.get(f"/api/v1/tasks/{frame.task_id}").json()["status"] == "done"
    assert case.provider.run_turn.await_count == 2
    assert len({call.args[0] for call in case.harness.runtime.bind.await_args_list}) == 1
    with psycopg.connect(case.database) as connection:
        rows = connection.execute(
            "SELECT state_id,error_code FROM hangar.task_outcome ORDER BY created_at"
        ).fetchall()
        assert rows == [(3, "outcome_superseded"), (2, None)]
        assert connection.execute("SELECT count(*) FROM formation.worker_binding").fetchone() == (
            1,
        )


def test_task_wide_stop_suppresses_an_accepted_update_before_steering(updating):
    from formation.scheduling_dispatch.stops import stopped
    from hangar.task_delivery.stopping import StopController
    from test_task_stop import command
    from wingman_wire.protocol import Stop

    case = updating
    frame = case.input_frame()
    case.client.portal.call(case.controller.accept, frame)
    response = command(case.client, frame.task_id, "stops", key="stop")
    assert response.status_code == 201
    with psycopg.connect(case.database) as connection:
        control = Stop.model_validate(
            connection.execute("SELECT body FROM formation.task_stop").fetchone()[0]
        )
    controller = StopController(case.db, case.agents.settings, case.harness)
    case.client.portal.call(controller.accept, control)
    confirmed = case.client.portal.call(controller.process, control.stop_id)
    assert confirmed.state == "confirmed"
    case.client.portal.call(
        stopped, case.client.app.state.database, case.agents.settings.node_id, confirmed
    )
    assert case.client.portal.call(case.controller.process, frame.dispatch_id)["state_id"] == 5
    assert case.provider.steer.await_count == 0
    assert case.client.portal.call(case.controller.reports) == []
    assert case.client.get(f"/api/v1/tasks/{frame.task_id}").json()["status"] == "stopped_by_user"


@pytest.mark.parametrize("updating", ["files"], indirect=True)
def test_an_attached_update_has_no_input_or_steering_until_all_bytes_are_available(updating):
    from wingman_wire.errors import ApiError

    case, fixture = updating, updating.file_fixture
    reference = fixture.attachments[0]
    local = fixture.cache.directory / reference["hash"]
    local.unlink()
    frame = case.input_frame(attachments=[reference])
    fixture.transport.failed_hash = reference["hash"]
    with pytest.raises(ApiError) as error:
        case.client.portal.call(case.controller.accept, frame)
    assert error.value.status == 503 and case.provider.steer.await_count == 0
    with psycopg.connect(case.database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.conversation_entry").fetchone() == (
            1,
        )
        assert connection.execute(
            "SELECT count(*) FROM hangar.task_delivery WHERE operation='update'"
        ).fetchone() == (0,)
    fixture.transport.failed_hash = None
    case.client.portal.call(case.controller.accept, frame)
    assert local.read_bytes() == fixture.contents[0]
    assert case.client.portal.call(case.controller.process, frame.dispatch_id)["state_id"] == 3
    assert case.provider.steer.await_count == 1 and str(local) in case.received[0]
