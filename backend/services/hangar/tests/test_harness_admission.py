"""A saved prompt is the sole immutable input for one idempotent turn request."""

import asyncio
from uuid import uuid4

import pytest
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_harness.turn import CommanderText, accept_commander_text
from hangar.chat_adapter.inbox import Incoming, bind_account, receive
from test_harness_runtime import Runtime
from wingman_wire.errors import ApiError


async def test_concurrent_retry_keeps_one_prepared_prompt(creation_job, administrator):
    job = creation_job
    request = CommanderText(request_id=uuid4(), instance_id=administrator, text="Exact\nmessage 🛩")
    results = await asyncio.gather(
        *(accept_commander_text(job.database, job.settings, request) for _ in range(10))
    )
    assert len({row["id"] for row in results}) == 1
    row = results[0]
    assert row["state"] == "pending" and row["attempted_at"] is None
    assert row["prompt"].endswith("Commander message:\nExact\nmessage 🛩")
    assert "Commander’s requests" in row["prompt"]
    assert row["model"] == "openai/gpt-6.1-sol" and row["effort"] == "low"
    async with job.database.transaction() as connection:
        assert (
            await (
                await connection.execute("SELECT count(*) AS n FROM hangar.conversation_entry")
            ).fetchone()
        )["n"] == 1
    with pytest.raises(ApiError) as error:
        await accept_commander_text(
            job.database, job.settings, request.model_copy(update={"text": "Other"})
        )
    assert error.value.body.code == "request_conflict"
    with pytest.raises(ApiError) as error:
        await accept_commander_text(
            job.database, job.settings, request.model_copy(update={"request_id": uuid4()})
        )
    assert error.value.body.code == "turn_pending"


async def test_drone_and_wrong_node_cannot_receive_commander_text(creation_job, administrator):
    job = creation_job
    for instance_id, settings, code in [
        (job.instance_id, job.settings, "task_input_required"),
        (administrator, job.settings.model_copy(update={"node_id": uuid4()}), "unknown_instance"),
    ]:
        with pytest.raises(ApiError) as error:
            await accept_commander_text(
                job.database,
                settings,
                CommanderText(
                    request_id=uuid4(), instance_id=instance_id, text="Do not record this"
                ),
            )
        assert error.value.body.code == code
    async with job.database.transaction() as connection:
        assert (
            await (
                await connection.execute("SELECT count(*) AS n FROM hangar.conversation_entry")
            ).fetchone()
        )["n"] == 0


async def test_memory_guidance_requires_original_dm_and_stays_with_accepted_prompt(
    creation_job,
    administrator,
):
    job = creation_job
    settings = job.settings.model_copy(
        update={
            "https_base": "https://hangar.test/prefix/api/v1",
            "formation_url": "https://formation.test/work/api/v1",
            "file_store_url": "https://files.test/objects/api/v1",
            "commander_handles": {"telegram": "owner"},
        }
    )
    runtime = Runtime()
    runtime.client.release.set()
    harness = AgentHarness(job.database, settings, runtime)
    ordinary = await harness.commander_text(
        CommanderText(
            request_id=uuid4(),
            instance_id=administrator,
            text="An internal prepared input",
        )
    )
    assert "GET https://hangar.test/prefix/api/v1/memory" in ordinary["prompt"]
    assert "POST https://hangar.test/prefix/api/v1/memory" not in ordinary["prompt"]
    assert "https://formation.test/work/api/v1/openapi.json" in ordinary["prompt"]
    assert "https://files.test/objects/api/v1/openapi.json" in ordinary["prompt"]
    assert "POST https://hangar.test/prefix/api/v1/chat/outbox" in ordinary["prompt"]
    account = await bind_account(job.database, settings, administrator, "telegram", "source-bot")
    original = await receive(
        job.database,
        settings,
        Incoming(
            account_id=account,
            message_id="original",
            dm_id="owner",
            sender_handle="owner",
            text="Remember that I prefer UTC timestamps.",
            attachments=[],
        ),
    )
    request = CommanderText(
        request_id=original["id"],
        instance_id=administrator,
        text="Remember that I prefer UTC timestamps.",
        source_message_id=original["id"],
    )
    result = await harness.commander_text(request)
    assert "POST https://hangar.test/prefix/api/v1/memory" in result["prompt"]
    assert str(original["id"]) in result["prompt"]
    assert result["prompt"].endswith("Commander message:\nRemember that I prefer UTC timestamps.")
    changed = AgentHarness(
        job.database,
        settings.model_copy(
            update={
                "https_base": "https://different.test/api/v1",
                "formation_url": "https://different.test/formation/api/v1",
                "file_store_url": None,
            }
        ),
        Runtime(),
    )
    assert await changed.commander_text(request) == result
    assert not changed.runtime.client.calls
    await harness.close()
    await changed.close()
