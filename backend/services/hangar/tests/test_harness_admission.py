"""A saved prompt is the sole immutable input for one idempotent turn request."""

import asyncio
from uuid import uuid4

import pytest
from hangar.agent_harness.turn import CommanderText, accept_commander_text
from hangar.agent_registry.spawning import SpawnRequest, reserve
from wingman_wire.errors import ApiError


@pytest.fixture
async def administrator(creation_job):
    job = creation_job
    async with job.database.transaction() as connection:
        definition = await (
            await connection.execute(
                "SELECT t.id AS template_id,r.recommended_harness_id AS harness_id,g.group_id "
                "FROM hangar.agent_template t JOIN hangar.agent_template_revision r "
                "ON r.template_id=t.id AND r.revision=t.revision "
                "JOIN hangar.agent_group_revision g ON g.base_group_id=2 "
                "WHERE t.code='hangar_administrator'"
            )
        ).fetchone()
        request = SpawnRequest(
            actor={"kind": "commander"},
            node_id=job.settings.node_id,
            label="Administrator",
            workspace=job.request.workspace,
            **definition,
            model="openai/gpt-6.1-sol",
            effort="low",
        )
        reserved = await reserve(connection, request, job.settings)
        await connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) "
            "VALUES (%s,%s,1,'native-admin')",
            (reserved["instance_id"], job.settings.node_id),
        )
        await connection.execute(
            "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s", (reserved["instance_id"],)
        )
    return reserved["instance_id"]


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
