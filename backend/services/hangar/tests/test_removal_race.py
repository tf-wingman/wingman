"""The same PostgreSQL membership lock orders new instance creation against removal."""

import asyncio

import pytest
from hangar.agent_registry import removal_reservation
from hangar.agent_registry.removal_reservation import RemoveNode, prepare
from hangar.agent_registry.seed import seed_catalog
from hangar.agent_registry.spawning import SpawnRequest, reserve
from test_node_commands import commands as commands
from test_removal_reservation import secondary
from wingman_wire.errors import ApiError


@pytest.mark.parametrize("first", ["spawn", "removal"])
async def test_spawn_and_removal_cannot_both_pass_admission(commands, tmp_path, monkeypatch, first):
    target = await secondary(commands)
    settings = commands.settings.model_copy(update={"node_id": target, "node_role": "secondary"})
    await seed_catalog(commands.database)
    async with commands.database.transaction() as connection:
        definition = await (
            await connection.execute(
                "SELECT t.id AS template_id,r.recommended_harness_id AS harness_id,g.group_id "
                "FROM hangar.agent_template t JOIN hangar.agent_template_revision r "
                "ON r.template_id=t.id AND r.revision=t.revision "
                "JOIN hangar.agent_group_revision g ON g.base_group_id=4 "
                "WHERE t.code='backend_developer'",
            )
        ).fetchone()
    request = SpawnRequest(
        actor={"kind": "commander"},
        node_id=target,
        label="Competing worker",
        **definition,
        workspace=str(tmp_path),
        model="openai/gpt-6.1-terra",
        effort="low",
    )
    entered, release = asyncio.Event(), asyncio.Event()

    class PausedInsert:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        async def execute(self, query, params=None):
            if first == "spawn" and query.startswith("INSERT INTO hangar.agent_instance "):
                entered.set()
                await release.wait()
            return await self.connection.execute(query, params)

    original = removal_reservation.local_blockers

    async def paused_blockers(*args):
        entered.set()
        await release.wait()
        return await original(*args)

    if first == "removal":
        monkeypatch.setattr(removal_reservation, "local_blockers", paused_blockers)

    async def spawn():
        async with commands.database.transaction() as connection:
            return await reserve(PausedInsert(connection), request, settings)

    async def remove():
        return await prepare(
            commands.directory,
            target,
            RemoveNode(actor={"kind": "commander"}),
            "remove",
            '"membership-2"',
        )

    leading = asyncio.create_task(spawn() if first == "spawn" else remove())
    trailing = None
    try:
        await asyncio.wait_for(entered.wait(), 3)
        trailing = asyncio.create_task(remove() if first == "spawn" else spawn())
        await asyncio.sleep(0.03)
        assert not trailing.done()
        release.set()
        await asyncio.wait_for(leading, 3)
        with pytest.raises(ApiError) as error:
            await asyncio.wait_for(trailing, 3)
        assert error.value.body.code == (
            "node_removal_blocked" if first == "spawn" else "node_not_available"
        )
        async with commands.database.transaction() as connection:
            row = await (
                await connection.execute(
                    "SELECT spawning_fenced FROM hangar.node WHERE id=%s", (target,)
                )
            ).fetchone()
            assert row["spawning_fenced"] is (first == "removal")
    finally:
        release.set()
        for task in (leading, trailing):
            if task and not task.done():
                task.cancel()
        await asyncio.gather(
            *[task for task in (leading, trailing) if task], return_exceptions=True
        )
