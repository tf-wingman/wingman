import pytest
from wingman_wire.errors import ApiError
from wingman_wire.paging import Snapshots


async def test_snapshot_survives_mutation_and_rejects_other_filters(db):
    snapshots = Snapshots(db)
    rows = [{"id": n, "label": f"Original {n}"} for n in range(5)]
    async with db.transaction() as connection:
        first = await snapshots.page(connection, {"q": "original"}, rows, limit=2)
    rows[2]["label"] = "Changed"
    async with db.transaction() as connection:
        second = await snapshots.page(
            connection, {"q": "original"}, cursor=first["next_cursor"], limit=2
        )
        assert second["items"][0]["label"] == "Original 2"
        with pytest.raises(ApiError, match="different filters"):
            await snapshots.page(connection, {"q": "changed"}, cursor=first["next_cursor"])
        await connection.execute(
            "UPDATE formation.read_snapshot SET expires_at=as_of+interval '1 microsecond'"
        )
        with pytest.raises(ApiError) as error:
            await snapshots.page(connection, {"q": "original"}, cursor=first["next_cursor"])
        assert error.value.status == 410
