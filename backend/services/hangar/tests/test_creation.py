"""Native creation faults preserve identity and never repeat an ambiguous session/new."""

import asyncio
import os
from pathlib import Path
from uuid import uuid4

import pytest
from hangar.agent_registry.catalog import Catalog
from hangar.agent_registry.creation import InstanceCreation
from hangar.agent_registry.lifecycle import record_thread_loss
from hangar.coding_agent_connector.jsonrpc import ProcessClosed
from hangar.coding_agent_connector.opencode import Session, UnsupportedSetting
from hangar.coding_agent_connector.runtime import OpenCodeRuntime


class Provider:
    def __init__(self):
        self.creates = 0
        self.settings_calls = 0
        self.create_failure = None
        self.settings_failure = None
        self.info = {"agentInfo": {"name": "Test provider"}, "agentCapabilities": {}}
        self.session = None
        self.started = asyncio.Event()
        self.wait = None

    async def create_thread(self, workspace):
        self.creates += 1
        self.started.set()
        if self.wait:
            await self.wait.wait()
        if self.create_failure:
            raise self.create_failure
        self.session = Session(
            f"native-{uuid4()}",
            workspace,
            [
                {
                    "id": "model",
                    "currentValue": "openai/gpt-6.1-terra",
                    "options": [{"value": "openai/gpt-6.1-terra"}],
                },
                {"id": "effort", "currentValue": "low", "options": [{"value": "low"}]},
            ],
        )
        return self.session

    async def settings(self, session, **kwargs):
        self.settings_calls += 1
        if self.settings_failure:
            raise self.settings_failure
        return {"model": session.value("model"), "effort": session.value("effort")}


class Runtime:
    def __init__(self):
        self.client = Provider()
        self.binds = 0
        self.failure = None

    async def provider(self, *args, connector_id=1):
        assert connector_id == 1
        if self.failure:
            raise self.failure
        return self.client

    async def bind(self, thread_ref, workspace, *, connector_id=1):
        assert connector_id == 1
        self.binds += 1
        assert thread_ref == self.client.session.thread_id
        assert workspace == self.client.session.workspace
        return self.client, self.client.session


def worker(job, runtime):
    return InstanceCreation(job.database, job.settings, runtime)


async def test_concurrent_creators_produce_one_thread_and_one_confirmed_receipt(creation_job):
    runtime = Runtime()
    creation = worker(creation_job, runtime)
    results = await asyncio.gather(
        creation.process(creation_job.instance_id), creation.process(creation_job.instance_id)
    )
    successful = next(result for result in results if result is not None)
    assert successful[0] == 201 and successful[1]["status"] == "idle"
    assert successful[1]["thread_ref"] == runtime.client.session.thread_id
    assert runtime.client.creates == 1

    assert await creation.process(creation_job.instance_id) is None
    async with creation_job.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT response_status,response_body FROM hangar.operation_receipt WHERE id=%s",
                (creation_job.receipt_id,),
            )
        ).fetchone()
        assert (row["response_status"], row["response_body"]) == successful
        capabilities = await (
            await connection.execute("SELECT supported_settings FROM hangar.connector_observation")
        ).fetchone()
        assert capabilities["supported_settings"] == [
            {"model": "openai/gpt-6.1-terra", "efforts": ["low"]}
        ]
        profile = await Catalog().read(connection, "harnesses", creation_job.request.harness_id)
        assert profile["supported_settings"] == capabilities["supported_settings"]
        observation = profile["capabilities"]["observations"][0]
        assert observation["node"]["id"] == str(creation_job.settings.node_id)
        assert (
            observation["observed_at"]
            and observation["capabilities"]["agent"]["name"] == "Test provider"
        )


async def test_unknown_native_effect_is_held_and_recovery_does_not_create_again(creation_job):
    runtime = Runtime()
    runtime.client.create_failure = ProcessClosed("Lost response after possible create")
    creation = worker(creation_job, runtime)
    first = await creation.process(creation_job.instance_id)
    assert first[0] == 202 and first[1]["status"] == "uncertain"
    assert await creation.process(creation_job.instance_id) == first
    assert runtime.client.creates == 1
    async with creation_job.database.transaction() as connection:
        count = await (
            await connection.execute("SELECT count(*) AS count FROM hangar.conversation_entry")
        ).fetchone()
        assert count["count"] == 1


async def test_configuration_recovery_reconnects_known_thread(creation_job):
    runtime = Runtime()
    runtime.client.settings_failure = ProcessClosed("Settings confirmation lost")
    first = await worker(creation_job, runtime).process(creation_job.instance_id)
    assert first[0] == 202 and first[1]["thread_ref"]
    runtime.client.settings_failure = None
    recovered = await worker(creation_job, runtime).process(creation_job.instance_id)
    assert recovered[0] == 201 and recovered[1]["thread_ref"] == first[1]["thread_ref"]
    assert runtime.binds == 1 and runtime.client.creates == 1


async def test_unsupported_settings_preserve_ended_instance_and_native_binding(creation_job):
    runtime = Runtime()
    runtime.client.settings_failure = UnsupportedSetting("effort", "Unavailable effort")
    result = await worker(creation_job, runtime).process(creation_job.instance_id)
    assert result[0] == 422 and result[1]["fields"][0]["path"] == "effort"
    async with creation_job.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT ended_at,end_reason FROM hangar.agent_instance WHERE id=%s",
                (creation_job.instance_id,),
            )
        ).fetchone()
        assert row["ended_at"] and row["end_reason"] == "unsupported_setting"
        assert await (await connection.execute("SELECT id FROM hangar.thread_binding")).fetchone()


async def test_cancelled_creator_cannot_repeat_unconfirmed_native_request(creation_job):
    runtime = Runtime()
    runtime.client.wait = asyncio.Event()
    creation = worker(creation_job, runtime)
    attempt = asyncio.create_task(creation.process(creation_job.instance_id))
    await runtime.client.started.wait()
    attempt.cancel()
    with pytest.raises(asyncio.CancelledError):
        await attempt
    result = await worker(creation_job, runtime).process(creation_job.instance_id)
    assert result[0] == 202 and result[1]["status"] == "uncertain"
    assert runtime.client.creates == 1


@pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1", reason="Enable installed OpenCode qualification"
)
async def test_real_provider_creation_binds_and_recovers_same_thread(creation_job):
    runtime = OpenCodeRuntime()
    thread_ref = None
    try:
        created = await worker(creation_job, runtime).process(creation_job.instance_id)
        assert created[0] == 201 and created[1]["status"] == "idle", created
        thread_ref = created[1]["thread_ref"]
        assert created[1]["model"] == "openai/gpt-6.1-terra" and created[1]["effort"] == "low"
        await runtime.close()

        provider, session = await runtime.bind(thread_ref, Path(creation_job.request.workspace))
        assert session.thread_id == thread_ref and session.value("model") == created[1]["model"]
    finally:
        if thread_ref:
            provider = await runtime.provider(Path(creation_job.request.workspace))
            await provider.rpc.call("session/delete", {"sessionId": thread_ref})
        await runtime.close()


async def test_confirmed_loss_ends_once_without_rewriting_successful_creation(creation_job):
    runtime = Runtime()
    assert (await worker(creation_job, runtime).process(creation_job.instance_id))[0] == 201
    async with creation_job.database.transaction() as connection:
        first = await record_thread_loss(
            connection, creation_job.instance_id, creation_job.settings.node_id
        )
        second = await record_thread_loss(
            connection, creation_job.instance_id, creation_job.settings.node_id
        )
        assert first == second
        instance = await (
            await connection.execute(
                "SELECT ended_at,end_reason FROM hangar.agent_instance WHERE id=%s",
                (creation_job.instance_id,),
            )
        ).fetchone()
        assert instance["ended_at"] and instance["end_reason"] == "thread_lost"
        receipt = await (
            await connection.execute(
                "SELECT response_status FROM hangar.operation_receipt WHERE id=%s",
                (creation_job.receipt_id,),
            )
        ).fetchone()
        assert receipt["response_status"] == 201
        count = await (
            await connection.execute("SELECT count(*) AS count FROM hangar.conversation_entry")
        ).fetchone()
        assert count["count"] == 1
