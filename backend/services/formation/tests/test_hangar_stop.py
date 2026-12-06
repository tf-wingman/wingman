"""Native cancellation requires completion evidence and cannot release a different execution."""

import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import psycopg
import pytest
from formation.scheduling_dispatch.stops import stopped
from hangar.agent_harness.runtime import AgentHarness
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.coding_agent_connector.opencode import TurnResult
from hangar.task_delivery.admission import accept_start
from hangar.task_delivery.stopping import StopController
from test_hangar_task_admission import saved_dispatch
from test_task_stop import command
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Stop


@pytest.fixture
def stop_case(formation_client, project_agents, accepted_task, hosting_database, database):
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(return_value=TurnResult("", "cancelled", "native-stop", None)),
        interrupt=AsyncMock(),
    )
    runtime = SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace())))
    harness = AgentHarness(hosting_database, project_agents.settings, runtime)
    frame = saved_dispatch(database)
    with psycopg.connect(database) as connection:
        # Formation claimed the send; a transport may now deliver it before or after the stop.
        connection.execute("UPDATE formation.dispatch SET first_sent_at=clock_timestamp()")

    def request():
        response = command(formation_client, accepted_task["task_id"], "stops", key="stop")
        assert response.status_code == 201, response.text
        with psycopg.connect(database) as connection:
            return Stop.model_validate(
                connection.execute("SELECT body FROM formation.task_stop").fetchone()[0]
            )

    return SimpleNamespace(
        client=formation_client,
        database=database,
        db=hosting_database,
        settings=project_agents.settings,
        frame=frame,
        provider=provider,
        harness=harness,
        controller=StopController(hosting_database, project_agents.settings, harness),
        request=request,
    )


def accept(case):
    return case.client.portal.call(accept_start, case.db, case.settings, case.frame)


@pytest.mark.parametrize("already_accepted", [False, True])
def test_stop_prevents_a_never_attempted_input_and_replays_without_native_work(
    stop_case, already_accepted
):
    case = stop_case
    if already_accepted:
        accept(case)
    frame = case.request()
    with pytest.raises(ApiError):
        case.client.portal.call(
            case.controller.accept, frame.model_copy(update={"agent_id": uuid4()})
        )
    report = case.client.portal.call(case.controller.accept, frame)
    assert report.state == "confirmed"
    assert case.client.portal.call(case.controller.accept, frame) == report
    assert case.client.portal.call(case.controller.process, frame.stop_id) == report
    if already_accepted:
        replay = accept(case)
        assert replay["state_id"] == 5
        assert (
            case.client.portal.call(case.harness.process, case.frame.dispatch_id)["state"]
            == "rejected"
        )
    else:
        with pytest.raises(ApiError) as rejected:
            accept(case)
        assert rejected.value.body.code == "execution_stopped"
    with pytest.raises(ApiError) as changed:
        case.client.portal.call(
            case.controller.accept, frame.model_copy(update={"reason": "Changed body"})
        )
    assert changed.value.body.code == "stop_conflict"
    assert case.provider.run_turn.await_count == 0
    case.client.portal.call(stopped, case.client.app.state.database, case.settings.node_id, report)
    assert case.client.portal.call(case.controller.reports) == []
    with psycopg.connect(case.database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.conversation_entry").fetchone() == (
            1 if already_accepted else 0,
        )


def test_stop_between_administration_claim_and_attempt_prevents_provider_invocation(stop_case):
    case = stop_case
    accept(case)
    entered, release = threading.Event(), asyncio.Event()

    async def settings(*args, **kwargs):
        entered.set()
        await release.wait()
        return {"model": "openai/gpt-6.1-terra", "effort": "low"}

    case.provider.settings.side_effect = settings
    future = case.client.portal.start_task_soon(case.harness.process, case.frame.dispatch_id)
    assert entered.wait(3)
    try:
        report = case.client.portal.call(case.controller.accept, case.request())
        assert report.state == "confirmed"
    finally:
        case.client.portal.call(release.set)
    assert future.result(timeout=3)["state"] == "rejected"
    assert case.provider.run_turn.await_count == 0


def test_cancel_notification_waits_for_the_target_native_turn_to_finish(stop_case):
    case = stop_case
    accept(case)
    running, release = threading.Event(), asyncio.Event()

    async def work(session, prompt, dispatch_id, **kwargs):
        kwargs["on_started"]()
        running.set()
        await release.wait()
        return TurnResult("", "cancelled", "native-stop", None)

    async def interrupt(session, dispatch_id):
        assert dispatch_id == str(case.frame.dispatch_id)
        release.set()

    case.provider.run_turn.side_effect = work
    case.provider.interrupt.side_effect = interrupt
    future = case.client.portal.start_task_soon(case.harness.process, case.frame.dispatch_id)
    assert running.wait(3)
    try:
        for _ in range(150):
            if (
                case.client.portal.call(case.harness.current, case.frame.dispatch_id)["state"]
                == "running"
            ):
                break
            time.sleep(0.01)
        frame = case.request()
        report = case.client.portal.call(case.controller.accept, frame)
        assert report.state == "uncertain" and not future.done()
        confirmed = case.client.portal.call(case.controller.process, frame.stop_id)
        assert confirmed.state == "confirmed"
        assert future.result(timeout=3)["state"] == "completed"
        assert case.provider.run_turn.await_count == case.provider.interrupt.await_count == 1
        case.client.portal.call(
            stopped, case.client.app.state.database, case.settings.node_id, confirmed
        )
        with psycopg.connect(case.database) as connection:
            assert connection.execute(
                "SELECT state_id,resolved_at IS NOT NULL FROM hangar.task_delivery"
            ).fetchone() == (2, True)
            assert connection.execute("SELECT state_id FROM hangar.task_outcome").fetchone() == (3,)
        assert case.client.portal.call(case.controller.accept, frame) == confirmed
        assert case.provider.interrupt.await_count == 1
    finally:
        case.client.portal.call(release.set)
        future.result(timeout=3)


def test_lost_native_confirmation_remains_uncertain_and_does_not_invoke_a_fresh_turn(stop_case):
    case = stop_case
    accept(case)
    case.provider.run_turn.side_effect = RequestTimeout("The connector lost confirmation")
    assert (
        case.client.portal.call(case.harness.process, case.frame.dispatch_id)["state"]
        == "uncertain"
    )
    frame = case.request()
    report = case.client.portal.call(case.controller.accept, frame)
    assert report.state == "uncertain"
    report = case.client.portal.call(case.controller.process, frame.stop_id)
    assert report.state == "uncertain" and case.provider.interrupt.await_count == 0
    case.client.portal.call(stopped, case.client.app.state.database, case.settings.node_id, report)
    assert case.provider.run_turn.await_count == 1
    assert case.harness.runtime.bind.await_count == 1
    with psycopg.connect(case.database) as connection:
        assert connection.execute(
            "SELECT state_id,stopped_at FROM formation.task_stop"
        ).fetchone() == (3, None)
