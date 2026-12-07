"""Retirement and instance reservation take conflicting locks on the same identity."""

import asyncio

import pytest
from hangar.agent_registry.catalog import Catalog
from hangar.agent_registry.catalog_commands import write
from hangar.agent_registry.catalog_models import Command, GroupClone, HarnessClone
from hangar.agent_registry.spawning import reserve
from psycopg import sql
from psycopg.types.json import Jsonb
from wingman_wire.database import fingerprint
from wingman_wire.errors import ApiError


@pytest.mark.parametrize("collection", ["groups", "harnesses"])
@pytest.mark.parametrize("first", ["spawn", "retire"])
async def test_retirement_cannot_race_a_new_binding(creation_job, monkeypatch, collection, first):
    job = creation_job
    source_id = job.request.group_id if collection == "groups" else job.request.harness_id
    async with job.database.transaction() as connection:
        source = await Catalog().read(connection, collection, source_id)
        await connection.execute(
            "INSERT INTO hangar.connector_observation "
            "(node_id,connector_id,supported_settings,capabilities) VALUES (%s,1,%s,'{}')",
            (job.settings.node_id, Jsonb([{"model": "openai/gpt-6.1-terra", "efforts": ["low"]}])),
        )
    Clone = GroupClone if collection == "groups" else HarnessClone
    overrides = {"name": "Race definition"}
    if collection == "harnesses":
        overrides.update(default_model="openai/gpt-6.1-terra", default_effort="low")
    _, custom = await write(
        job.database,
        collection,
        Clone(
            actor={"kind": "commander"},
            source_revision=source["revision"],
            overrides=overrides,
        ),
        "race-clone",
        record_id=source_id,
        operation="clone",
    )
    request = job.request.model_copy(
        update={
            "group_id" if collection == "groups" else "harness_id": custom["id"],
        }
    )
    entered, release = asyncio.Event(), asyncio.Event()
    original = Catalog.read

    async def paused_read(self, connection, *args, **kwargs):
        body = await original(self, connection, *args, **kwargs)
        if first == "retire":
            entered.set()
            await release.wait()
        return body

    monkeypatch.setattr(Catalog, "read", paused_read)

    class PausedInsert:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        async def execute(self, query, params=None):
            if (
                first == "spawn"
                and isinstance(query, str)
                and query.startswith("INSERT INTO hangar.agent_instance ")
            ):
                entered.set()
                await release.wait()
            return await self.connection.execute(query, params)

    async def spawn():
        async with job.database.transaction() as connection:
            return await reserve(PausedInsert(connection), request, job.settings)

    async def retire():
        return await write(
            job.database,
            collection,
            Command(actor={"kind": "commander"}),
            "race-remove",
            record_id=custom["id"],
            operation="remove",
            if_match=f'"{fingerprint(custom)}"',
        )

    leading = asyncio.create_task(spawn() if first == "spawn" else retire())
    trailing = None
    try:
        await asyncio.wait_for(entered.wait(), 3)
        trailing = asyncio.create_task(retire() if first == "spawn" else spawn())
        await asyncio.sleep(0.03)
        assert not trailing.done()
        release.set()
        await asyncio.wait_for(leading, 3)
        with pytest.raises(ApiError) as error:
            await asyncio.wait_for(trailing, 3)
        assert error.value.body.code == (
            "definition_changed" if first == "spawn" else "unavailable_definition"
        )
        async with job.database.transaction() as connection:
            row = await (
                await connection.execute(
                    sql.SQL("SELECT deleted_at FROM {} WHERE id=%s").format(
                        sql.Identifier(
                            "hangar", "agent_group" if collection == "groups" else "harness_profile"
                        )
                    ),
                    (custom["id"],),
                )
            ).fetchone()
            assert (row["deleted_at"] is not None) == (first == "retire")
    finally:
        release.set()
        for task in (leading, trailing):
            if task and not task.done():
                task.cancel()
        await asyncio.gather(
            *[task for task in (leading, trailing) if task], return_exceptions=True
        )
