"""Usage is counted by UTC completion, including ended agents and partial provider measurements."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from hangar.agent_registry.lifecycle import record_thread_loss
from hangar.commander import summary
from hangar.conversation.record import EntryDraft, append
from psycopg.types.json import Jsonb


async def completed(job, agent_id, at, usage):
    async with job.database.transaction() as connection:
        conversation = await (
            await connection.execute(
                "SELECT id FROM hangar.conversation WHERE instance_id=%s", (agent_id,)
            )
        ).fetchone()
        entries = []
        for kind in ("input", "result"):
            entries.append(
                await append(
                    connection,
                    conversation["id"],
                    EntryDraft(
                        kind=kind,
                        actor={"kind": "system"},
                        text="Recorded telemetry fixture",
                        attachments=[],
                    ),
                )
            )
        await connection.execute(
            "INSERT INTO hangar.thread_turn "
            "(request_id,request_fingerprint,instance_id,input_entry_id,output_entry_id,"
            "state_id,model,effort,completed_at,usage) "
            "VALUES (%s,'fixture',%s,%s,%s,3,'model','low',%s,%s)",
            (
                uuid4(),
                agent_id,
                entries[0]["id"],
                entries[1]["id"],
                at,
                Jsonb(usage) if usage is not None else None,
            ),
        )


async def test_token_counts_use_completion_dates_and_distinguish_missing_from_zero(
    creation_job, administrator
):
    job = creation_job
    now = datetime(2026, 12, 6, 12, tzinfo=UTC)
    first = datetime(2026, 11, 30, tzinfo=UTC)
    await completed(
        job,
        administrator,
        first - timedelta(microseconds=1),
        {"inputTokens": 999, "outputTokens": 999},
    )
    await completed(job, administrator, first, {"inputTokens": 0, "outputTokens": 0})
    await completed(
        job, administrator, first + timedelta(days=1), {"inputTokens": 10, "outputTokens": None}
    )
    await completed(job, administrator, first + timedelta(days=2), None)
    await completed(job, administrator, now, {"inputTokens": True, "outputTokens": -1})
    await completed(job, administrator, now, {"inputTokens": "10", "outputTokens": 1.5})
    await completed(job, administrator, now, {"inputTokens": 30, "outputTokens": 5})
    await completed(
        job, administrator, first + timedelta(days=7), {"inputTokens": 999, "outputTokens": 999}
    )
    async with job.database.transaction() as connection:
        await record_thread_loss(connection, administrator, job.settings.node_id)
    body = await summary(job.database, job.settings, now=now)
    metrics = {row.code: row for row in body.metrics}
    assert metrics["agent_count"].value == 1
    assert metrics["reachable_node_count"].value == 0
    assert metrics["input_tokens_7d"].value == 40
    assert metrics["input_tokens_7d"].reporting_count == 3
    assert metrics["input_tokens_7d"].eligible_count == 6
    assert metrics["output_tokens_7d"].value == 5
    assert metrics["output_tokens_7d"].reporting_count == 2
    assert metrics["total_tokens_7d"].value == 45
    assert metrics["total_tokens_7d"].state == "partial"
    assert metrics["total_tokens_7d"].reporting_count == 2
    days = [{row.code: row for row in bucket.metrics} for bucket in body.daily]
    assert days[0]["total_tokens"].value == 0 and days[0]["total_tokens"].state == "measured"
    assert days[1]["total_tokens"].value == 10 and days[1]["total_tokens"].state == "partial"
    assert days[2]["total_tokens"].value is None and days[2]["total_tokens"].state == "missing"
    assert days[3]["total_tokens"].value == 0 and days[3]["total_tokens"].eligible_count == 0
    assert sum(row["input_tokens"].value or 0 for row in days) == 40


async def test_empty_usage_is_measured_zero_and_node_count_uses_current_observations(creation_job):
    job = creation_job
    now = datetime.now(UTC)
    async with job.database.transaction() as connection:
        await connection.execute(
            "INSERT INTO hangar.node_observation (node_id,reachability_id,observed_at) "
            "VALUES (%s,2,%s)",
            (job.settings.node_id, now - timedelta(seconds=1)),
        )
    result = await summary(job.database, job.settings, now=now)
    metrics = {row.code: row for row in result.metrics}
    assert metrics["reachable_node_count"].value == 1
    assert metrics["total_tokens_7d"].state == "measured" and metrics["total_tokens_7d"].value == 0
    later = await summary(job.database, job.settings, now=now + timedelta(seconds=61))
    assert next(row.value for row in later.metrics if row.code == "reachable_node_count") == 0


def test_commander_is_served_under_the_hangar_prefix(database, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from hangar.app import create_app
    from test_node_api import node_settings

    monkeypatch.setattr("hangar.agent_registry.nodes.socket.gethostname", lambda: "main")
    settings, config = node_settings(
        tmp_path, monkeypatch, database, uuid4(), uuid4(), "main", "main"
    )
    with TestClient(create_app(settings, config)) as client:
        response = client.get("/hangar/api/v1/commander")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["deployment"]["id"] == str(settings.deployment_id)
        assert len(body["daily"]) == 7
        assert (
            next(row for row in body["metrics"] if row["code"] == "total_tokens_7d")["value"] == 0
        )
        schema = client.get("/hangar/api/v1/openapi.json").json()
        assert "/api/v1/commander" in schema["paths"]
