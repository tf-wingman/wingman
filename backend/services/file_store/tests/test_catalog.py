import asyncio
import hashlib
from uuid import uuid4

import pytest
from file_store.file_storage.catalog import Catalog
from file_store.file_storage.storage import DiskStorage, stage_upload
from wingman_wire.database import Database
from wingman_wire.errors import ApiError
from wingman_wire.settings import Settings


@pytest.fixture
async def catalog(database, tmp_path, monkeypatch):
    monkeypatch.setenv("WINGMAN_CATALOG_DSN", database)
    db = Database(
        Settings(
            service="file_store",
            deployment_id=uuid4(),
            deployment_label="Test",
            database={"dsn_env": "WINGMAN_CATALOG_DSN"},
        )
    )
    await db.open()
    yield Catalog(db, DiskStorage(tmp_path)), tmp_path
    await db.pool.close()


async def upload(catalog, path, value):
    async def chunks():
        yield value

    hash = hashlib.sha256(value).hexdigest()
    staged = await stage_upload(chunks(), path, hash, len(value))
    try:
        return await catalog.publish(staged, hash, None)
    finally:
        staged.path.unlink()


async def test_concurrent_publication_and_missing_original(catalog):
    service, path = catalog
    results = await asyncio.gather(upload(service, path, b"abc"), upload(service, path, b"abc"))
    assert sorted(status for status, body in results) == [200, 201]
    hash = results[0][1]["hash"]
    assert (await service.get(hash))["alias_count"] == 0
    assert (await service.metrics())["metrics"][0]["value"] == 1
    service.storage.path(hash).unlink()
    with pytest.raises(ApiError) as error:
        await service.ensure_available(await service.get(hash))
    assert error.value.status == 503
    assert (await service.get(hash))["availability"] == "unavailable"
    assert (await upload(service, path, b"abc"))[0] == 200
    await service.ensure_available(await service.get(hash))


async def test_alias_backfill_preserves_deduplicated_names(catalog):
    service, path = catalog
    _, result = await upload(service, path, b"abc")
    hash = result["hash"]
    async with service.database.transaction() as connection:
        # Override the owner projection to inject missed and out-of-order reference commits.
        await connection.execute(
            "CREATE TABLE hangar.attachment_fixture (id uuid PRIMARY KEY,hash text,filename text)"
        )
        await connection.execute(
            "CREATE OR REPLACE VIEW hangar.attachment_reference "
            "AS SELECT * FROM hangar.attachment_fixture"
        )
        for name in ("second.txt", "first.txt", "first.txt"):
            await connection.execute(
                "INSERT INTO hangar.attachment_fixture VALUES (%s,%s,%s)", (uuid4(), hash, name)
            )
    await service.reconcile_aliases()
    await service.reconcile_aliases()
    row = await service.get(hash)
    assert row["alias_count"] == 2
    assert row["display_name"] == "first.txt"
    async with service.database.transaction() as connection:
        assert await service.names(connection, hash) == [
            {"filename": "first.txt"},
            {"filename": "second.txt"},
        ]
