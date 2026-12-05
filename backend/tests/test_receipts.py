import asyncio
from uuid import uuid4

import pytest
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor


async def test_concurrent_receipts_and_changed_request(db):
    async def command():
        receipt = Receipt(db, Actor(kind="commander"), "test", "same-key", {"count": 1})
        async with db.transaction() as connection:
            replay = await receipt.begin(connection)
            if replay:
                return replay
            await asyncio.sleep(0.02)
            body = {"id": str(uuid4())}
            await receipt.finish(connection, 201, body)
            return 201, body

    results = await asyncio.gather(command(), command())
    assert results[0] == results[1]
    async with db.transaction() as connection:
        receipt = Receipt(db, Actor(kind="commander"), "test", "same-key", {"count": 2})
        with pytest.raises(ApiError, match="different request"):
            await receipt.begin(connection)
