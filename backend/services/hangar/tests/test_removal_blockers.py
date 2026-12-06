"""Idle Coordinators can retire, while live workers and unfinished native effects block removal."""

from uuid import uuid4

import pytest
from hangar.agent_harness.turn import CommanderText, accept_commander_text
from hangar.agent_registry.lifecycle import record_thread_loss
from hangar.agent_registry.removal_blockers import local_blockers
from hangar.agent_registry.spawning import SpawnRequest, reserve


@pytest.fixture
async def idle_secondary(creation_job, administrator):
    job = creation_job
    settings = job.settings.model_copy(
        update={
            "node_id": uuid4(),
            "node_role": "secondary",
            "ssh_host": "secondary",
        }
    )
    async with job.database.transaction() as connection:
        await connection.execute(
            "INSERT INTO hangar.node "
            "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
            "VALUES (%s,%s,'owner','secondary',2,'https://secondary/api/v1','secondary')",
            (settings.node_id, settings.cluster_id),
        )
        definition = await (
            await connection.execute(
                "SELECT g.group_id,t.template_id,h.harness_id,a.workspace "
                "FROM hangar.agent_instance a "
                "JOIN hangar.agent_group_revision g ON g.id=a.group_revision_id "
                "JOIN hangar.agent_template_revision t ON t.id=a.template_revision_id "
                "JOIN hangar.harness_profile_revision h ON h.id=a.harness_revision_id "
                "WHERE a.id=%s",
                (administrator,),
            )
        ).fetchone()
        result = await reserve(
            connection,
            SpawnRequest(
                actor={"kind": "commander"},
                node_id=settings.node_id,
                label="Secondary Coordinator",
                **definition,
                model="openai/gpt-6.1-sol",
                effort="low",
            ),
            settings,
        )
        agent_id = result["instance_id"]
        await connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) "
            "VALUES (%s,%s,1,'secondary-admin')",
            (agent_id, settings.node_id),
        )
        await connection.execute(
            "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s", (agent_id,)
        )
    return settings, agent_id


async def test_main_live_workers_and_active_coordinators_are_named(creation_job, administrator):
    job = creation_job
    async with job.database.transaction() as connection:
        initial = await local_blockers(connection, job.settings.node_id)
        assert {item["kind"] for item in initial} == {"main", "instance"}
        assert {item["id"] for item in initial} == {str(job.settings.node_id), str(job.instance_id)}
        await connection.execute(
            "UPDATE hangar.agent_instance SET status_id=3 WHERE id=%s", (administrator,)
        )
        active = await local_blockers(connection, job.settings.node_id)
        assert {item["kind"] for item in active} == {"main", "instance", "coordinator"}


async def test_pending_turn_blocks_an_otherwise_idle_secondary(creation_job, idle_secondary):
    settings, agent_id = idle_secondary
    async with creation_job.database.transaction() as connection:
        assert await local_blockers(connection, settings.node_id) == []
    request = CommanderText(request_id=uuid4(), instance_id=agent_id, text="Review this request")
    await accept_commander_text(creation_job.database, settings, request)
    async with creation_job.database.transaction() as connection:
        assert await local_blockers(connection, settings.node_id) == [
            {"kind": "turn", "id": str(request.request_id), "label": "Secondary Coordinator"},
        ]


async def test_confirmed_thread_loss_blocks_until_formation_acknowledges(
    creation_job, idle_secondary
):
    settings, agent_id = idle_secondary
    async with creation_job.database.transaction() as connection:
        event_id = await record_thread_loss(connection, agent_id, settings.node_id)
        assert await local_blockers(connection, settings.node_id) == [
            {"kind": "thread_loss", "id": str(event_id), "label": "Secondary Coordinator"},
        ]
        await connection.execute(
            "UPDATE hangar.thread_loss SET reported_at=clock_timestamp(),response_body='{}'::jsonb "
            "WHERE id=%s",
            (event_id,),
        )
        assert await local_blockers(connection, settings.node_id) == []
