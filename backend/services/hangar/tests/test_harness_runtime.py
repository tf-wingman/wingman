"""Provider effects and Conversation history stay coherent through replay and process loss."""

import asyncio
import json
from contextlib import AsyncExitStack, aclosing
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from hangar.agent_harness.api import configure
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_harness.turn import CommanderText, accept_commander_text
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.coding_agent_connector.opencode import ThreadMissing, TurnResult
from hangar.coding_agent_connector.types import SteeringResult
from httpx import ASGITransport, AsyncClient
from wingman_wire.errors import ApiError, install_errors


class Provider:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.failure = None
        self.calls = []
        self.controls = []

    async def settings(self, session, **kwargs):
        return kwargs

    async def steer(self, session, prompt, request_id):
        self.controls.append((session.thread_id, request_id, prompt))
        return SteeringResult("delivered")

    async def interrupt(self, session, request_id):
        self.controls.append((session.thread_id, request_id, "interrupt"))

    async def run_turn(self, session, prompt, dispatch, *, timeout, on_started):
        self.calls.append((session.thread_id, prompt, dispatch))
        on_started()
        self.started.set()
        await self.release.wait()
        if self.failure:
            raise self.failure
        return TurnResult(
            "Exact result\n🛩",
            "end_turn",
            "provider-message",
            {"inputTokens": 0, "outputTokens": None},
        )


class Runtime:
    def __init__(self):
        self.client = Provider()
        self.failure = None

    async def bind(self, thread_ref, workspace, *, connector_id=1):
        assert connector_id == 1
        if self.failure:
            raise self.failure
        return self.client, SimpleNamespace(thread_id=thread_ref)


def request_for(instance_id):
    return CommanderText(request_id=uuid4(), instance_id=instance_id, text="Exact request")


def harness(job, runtime):
    return AgentHarness(job.database, job.settings, runtime)


async def test_coding_endpoint_recovers_the_same_conversation_and_never_routes_to_a_bot(
    creation_job, administrator, monkeypatch
):
    job, runtime = creation_job, Runtime()
    app = FastAPI()
    app.state.settings = job.settings
    app.state.database = job.database
    app.state.capabilities = []
    app.state.harness = harness(job, runtime)
    configure(app)
    install_errors(app)

    def one_frame_response(stream, **kwargs):
        # ASGITransport drains the body before responding, so bound each test connection.
        async def one_frame():
            async with aclosing(stream):
                yield await anext(stream)

        return StreamingResponse(one_frame(), **kwargs)

    monkeypatch.setattr("hangar.agent_harness.api.StreamingResponse", one_frame_response)
    async with job.database.transaction() as connection:
        await connection.execute(
            "INSERT INTO hangar.chat_account (instance_id,platform_id,external_account_id) "
            "VALUES (%s,1,'test-agent')",
            (administrator,),
        )
    request_id = uuid4()
    key = str(request_id)
    url = f"/api/v1/instances/{administrator}/turns"
    headers = {"Idempotency-Key": key}
    try:
        async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
            response = await client.post(url, json={"text": "Commander wording"}, headers=headers)
            assert response.status_code == 202, response.text
            assert response.json()["state"] == "pending"
            await asyncio.wait_for(runtime.client.started.wait(), 2)
            events = f"/api/v1/instances/{administrator}/events"
            runtime.on_text(key, "Live progress")
            event = await client.get(events)
            snapshot = json.loads(event.text.split("data: ", 1)[1])
            cursor = event.text.splitlines()[1].removeprefix("id: ")
            assert len(cursor) == 64
            assert (await client.get(events)).text == event.text
            assert snapshot["text"] == "Live progress"
            assert snapshot["turn"]["request_id"] == key
            question = asyncio.create_task(
                runtime.on_request(
                    key,
                    "File approval",
                    "Write report?",
                    [
                        {"id": "allow", "label": "Allow once"},
                        {"id": "deny", "label": "Decline"},
                    ],
                )
            )
            for _ in range(30):
                decision_state = (
                    await client.get(f"/api/v1/instances/{administrator}/coding")
                ).json()
                if decision_state["requests"]:
                    break
                await asyncio.sleep(0.01)
            decision = decision_state["requests"][0]
            assert "answer" in decision_state["actions"]
            answer_path = f"{url}/{key}/requests/{decision['id']}/answer"
            answer_keys = [{"Idempotency-Key": str(uuid4())} for _ in range(2)]
            answers = await asyncio.gather(
                client.post(answer_path, json={"choice": "allow"}, headers=answer_keys[0]),
                client.post(answer_path, json={"choice": "deny"}, headers=answer_keys[1]),
            )
            assert sorted(response.status_code for response in answers) == [200, 409]
            winner = 0 if answers[0].status_code == 200 else 1
            choice = await asyncio.wait_for(question, 2)
            assert choice == answers[winner].json()["choice"]
            repeated = await client.post(
                answer_path, json={"choice": choice}, headers=answer_keys[winner]
            )
            assert repeated.json() == answers[winner].json()
            control_headers = {"Idempotency-Key": str(uuid4())}
            arguments = {"json": {"text": "Refine the test"}, "headers": control_headers}
            control = f"{url}/{key}/steer"
            result = await client.post(control, **arguments)
            assert result.status_code == 202, result.text
            assert result.json()["state"] == "delivered"
            assert (await client.post(control, **arguments)).json() == result.json()
            assert len(runtime.client.controls) == 1
            runtime.client.release.set()
            await app.state.harness.process(request_id)
            event = await client.get(events, headers={"Last-Event-ID": cursor})
            assert event.text.splitlines()[1] != f"id: {cursor}"
            snapshot = json.loads(event.text.split("data: ", 1)[1])
            assert snapshot["text"] == "" and snapshot["turn"]["output_entry_id"]
            receipt = (await client.get(f"{url}/{key}")).json()
            replay = await client.post(url, json={"text": "Commander wording"}, headers=headers)
            assert replay.json() == receipt
            assert receipt["state"] == "completed" and receipt["output_entry_id"]
            assert len(runtime.client.calls) == 1
            late = await client.post(
                f"{url}/{key}/interrupt", json={}, headers={"Idempotency-Key": str(uuid4())}
            )
            assert late.status_code == 409
            assert len(runtime.client.controls) == 1
            assert (
                await client.post(url, json={"text": "Changed wording"}, headers=headers)
            ).status_code == 409
            assert (
                await client.get(f"/api/v1/instances/{job.instance_id}/turns/{key}")
            ).status_code == 404
        async with job.database.transaction() as connection:
            entry = await (
                await connection.execute(
                    "SELECT commander_text,text FROM hangar.conversation_entry WHERE id=%s",
                    (receipt["input_entry_id"],),
                )
            ).fetchone()
            assert entry["commander_text"] == "Commander wording"
            assert entry["text"] != entry["commander_text"]
            assert not await (
                await connection.execute(
                    "SELECT 1 FROM hangar.outgoing_message WHERE instance_id=%s", (administrator,)
                )
            ).fetchone()
    finally:
        runtime.client.release.set()
        await app.state.harness.close()


async def test_completion_replay_and_caller_disconnect_never_repeat_native_work(
    creation_job, administrator
):
    job, runtime = creation_job, Runtime()
    worker = harness(job, runtime)
    request = request_for(administrator)
    caller = asyncio.create_task(worker.commander_text(request))
    await runtime.client.started.wait()
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    # The model may be working for minutes. Every pool slot remains available.
    async with AsyncExitStack() as stack:
        for _ in range(job.settings.database.pool_max):
            await asyncio.wait_for(stack.enter_async_context(job.database.pool.connection()), 2)
    runtime.client.release.set()
    first = await worker.commander_text(request)
    second = await harness(job, Runtime()).commander_text(request)
    assert first == second and first["state"] == "completed"
    assert first["output"] == "Exact result\n🛩"
    assert first["usage"] == {"inputTokens": 0, "outputTokens": None}
    assert first["attempted_at"] <= first["started_at"] <= first["completed_at"]
    assert runtime.client.calls == [
        ("native-admin", [{"type": "text", "text": first["prompt"]}], str(request.request_id))
    ]
    async with job.database.transaction() as connection:
        rows = await (
            await connection.execute(
                "SELECT sequence,text,actor_agent_id FROM hangar.conversation_entry "
                "ORDER BY sequence"
            )
        ).fetchall()
        assert [row["sequence"] for row in rows] == [1, 2]
        assert rows[0]["text"] == first["prompt"] and rows[1]["text"] == first["output"]
        assert rows[1]["actor_agent_id"] == administrator
    await worker.close()


async def test_timeout_is_recorded_and_retries_stay_held(creation_job, administrator):
    job, runtime = creation_job, Runtime()
    runtime.client.failure = RequestTimeout("Private transport detail")
    runtime.client.release.set()
    request = request_for(administrator)
    worker = harness(job, runtime)
    first = await worker.commander_text(request)
    assert first["state"] == "uncertain" and first["error_code"] == "timeout"
    assert "Private" not in first["output"]
    restarted = harness(job, Runtime())
    assert await restarted.commander_text(request) == first
    assert not restarted.runtime.client.calls
    with pytest.raises(ApiError):
        await worker.commander_text(request_for(administrator))
    async with job.database.transaction() as connection:
        kinds = await (
            await connection.execute(
                "SELECT k.code FROM hangar.conversation_entry e "
                "JOIN hangar.conversation_entry_kind k "
                "ON k.id=e.kind_id ORDER BY e.sequence"
            )
        ).fetchall()
        assert [row["code"] for row in kinds] == ["input", "timeout"]


async def test_permanent_loss_preserves_input_and_ends_instance(creation_job, administrator):
    job, runtime = creation_job, Runtime()
    runtime.failure = ThreadMissing("native-admin")
    worker = harness(job, runtime)
    result = await worker.commander_text(request_for(administrator))
    assert result["state"] == "rejected" and result["error_code"] == "thread_lost"
    async with job.database.transaction() as connection:
        instance = await (
            await connection.execute(
                "SELECT status_id,end_reason FROM hangar.agent_instance WHERE id=%s",
                (administrator,),
            )
        ).fetchone()
        assert instance == {"status_id": 6, "end_reason": "thread_lost"}
        assert (
            await (
                await connection.execute("SELECT count(*) AS n FROM hangar.thread_loss")
            ).fetchone()
        )["n"] == 1


async def test_saved_attempt_after_crash_is_not_sent_again(creation_job, administrator):
    job, runtime = creation_job, Runtime()
    request = request_for(administrator)
    await accept_commander_text(job.database, job.settings, request)
    async with job.database.transaction() as connection:
        await connection.execute(
            "UPDATE hangar.thread_turn SET attempted_at=clock_timestamp() WHERE request_id=%s",
            (request.request_id,),
        )
    restarted = harness(job, runtime)
    await restarted.recover_interrupted()
    result = await restarted.process(request.request_id)
    assert result["attempted_at"] is not None
    assert result["state"] == "uncertain" and result["error_code"] == "execution_uncertain"
    assert not runtime.client.calls


async def test_settings_cannot_change_the_model_of_accepted_work(creation_job, administrator):
    from hangar.agent_registry.instance_commands import InstanceCommands
    from hangar.agent_registry.settings_change import InstanceSettingsPatch, apply
    from wingman_wire.database import fingerprint

    job = creation_job
    runtime = Runtime()
    commands = InstanceCommands(job.database, job.settings, runtime)
    await accept_commander_text(job.database, job.settings, request_for(administrator))
    async with job.database.transaction() as connection:
        current = await commands.directory.read(connection, administrator)
    with pytest.raises(ApiError) as error:
        await apply(
            commands,
            administrator,
            InstanceSettingsPatch(actor={"kind": "commander"}, effort="medium"),
            "settings-while-pending",
            f'"{fingerprint(current)}"',
        )
    assert error.value.body.code == "turn_pending"
    assert not runtime.client.calls


async def test_supervised_recovery_runs_only_a_never_attempted_prompt(creation_job, administrator):
    job, runtime = creation_job, Runtime()
    request = request_for(administrator)
    await accept_commander_text(job.database, job.settings, request)
    worker = harness(job, runtime)
    supervisor = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(runtime.client.started.wait(), 3)
        runtime.client.release.set()
        result = await worker.process(request.request_id)
        assert result["state"] == "completed"
        assert len(runtime.client.calls) == 1
    finally:
        supervisor.cancel()
        await asyncio.gather(supervisor, return_exceptions=True)
        await worker.close()


async def test_change_notification_follows_committed_start_and_outcome(creation_job, administrator):
    job, runtime = creation_job, Runtime()
    worker = harness(job, runtime)
    request = request_for(administrator)
    caller = asyncio.create_task(worker.commander_text(request))
    await asyncio.wait_for(worker.changed.wait(), 3)
    started = await worker.current(request.request_id)
    assert started["state"] == "running" and started["started_at"] is not None
    assert started["output_entry_id"] is None
    worker.changed.clear()
    runtime.client.release.set()
    await asyncio.wait_for(worker.changed.wait(), 3)
    finished = await worker.current(request.request_id)
    assert finished["state"] == "completed" and finished["output_entry_id"] is not None
    assert await caller == finished
