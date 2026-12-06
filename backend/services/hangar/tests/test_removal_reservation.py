"""Retries reuse removal identity and failed preconditions cannot leave a spawn fence."""

import asyncio
from uuid import uuid4

import pytest
from hangar.agent_registry.removal_reservation import RemoveNode, prepare
from test_node_commands import commands as commands
from test_node_commands import verified_probe
from wingman_wire.errors import ApiError


async def secondary(commands):
    request = await verified_probe(commands)
    await commands.add(request, "add", '"membership-1"')
    return commands.preflight.installed.id


async def test_concurrent_prepare_reuses_one_removal_and_records_local_fence_first(commands):
    target = await secondary(commands)
    request = RemoveNode(actor={"kind": "commander"})
    results = await asyncio.gather(
        *[
            prepare(commands.directory, target, request, "remove", '"membership-2"')
            for _ in range(3)
        ]
    )
    assert all(result == results[0] for result in results)
    status, body = results[0]
    assert status == 202 and body["state"] == "pending"
    async with commands.database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT n.spawning_fenced,n.removal_operation_id,r.state_id,r.membership_revision "
                "FROM hangar.node n JOIN hangar.node_retirement r ON r.id=n.removal_operation_id "
                "WHERE n.id=%s",
                (target,),
            )
        ).fetchone()
        assert row["spawning_fenced"] and str(row["removal_operation_id"]) == body["operation_id"]
        assert row["state_id"] == 1 and row["membership_revision"] == 2
        assert await commands.directory.membership_revision(connection) == 2
        assert (
            await (
                await connection.execute("SELECT count(*) AS n FROM hangar.node_retirement")
            ).fetchone()
        )["n"] == 1
        await connection.execute(
            "UPDATE hangar.cluster SET membership_revision=3 WHERE id=%s",
            (commands.settings.cluster_id,),
        )
    assert (
        await prepare(commands.directory, target, request, "remove", '"membership-2"') == results[0]
    )
    with pytest.raises(ApiError) as error:
        await prepare(commands.directory, target, request, "remove", '"membership-3"')
    assert error.value.body.code == "idempotency_conflict"


async def test_stale_revision_main_and_unknown_node_leave_no_operation_or_fence(commands):
    target = await secondary(commands)
    request = RemoveNode(actor={"kind": "commander"})
    for node_id, revision, code in (
        (target, 1, "membership_changed"),
        (commands.settings.node_id, 2, "node_removal_blocked"),
        (uuid4(), 2, "unknown_node"),
    ):
        with pytest.raises(ApiError) as error:
            await prepare(
                commands.directory, node_id, request, str(node_id), f'"membership-{revision}"'
            )
        assert error.value.body.code == code
    async with commands.database.transaction() as connection:
        assert (
            await (
                await connection.execute("SELECT count(*) AS n FROM hangar.node_retirement")
            ).fetchone()
        )["n"] == 0
        assert (
            await (
                await connection.execute(
                    "SELECT count(*) AS n FROM hangar.node WHERE spawning_fenced"
                )
            ).fetchone()
        )["n"] == 0
