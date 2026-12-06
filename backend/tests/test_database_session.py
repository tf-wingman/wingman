"""UTC structured timestamps do not depend on the PostgreSQL server or DSN timezone."""

from datetime import timedelta
from uuid import uuid4

import pytest
from psycopg.conninfo import make_conninfo
from wingman_wire.database import Database
from wingman_wire.settings import Settings


@pytest.mark.parametrize("service", ["hangar", "formation", "file_store"])
async def test_service_sessions_normalize_timestamps_without_losing_other_dsn_options(
    database, monkeypatch, service
):
    monkeypatch.setenv(
        "WINGMAN_SESSION_TEST_DSN",
        make_conninfo(database, options="-c timezone=Pacific/Honolulu -c statement_timeout=7000"),
    )
    settings = Settings(
        service=service,
        deployment_id=uuid4(),
        deployment_label="UTC session",
        database={"dsn_env": "WINGMAN_SESSION_TEST_DSN"},
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="test",
        ssh_host="test",
    )
    db = Database(settings)
    await db.open()
    try:
        async with db.transaction() as connection:
            row = await (
                await connection.execute(
                    "SELECT current_setting('TimeZone') AS timezone,"
                    "current_setting('statement_timeout') AS timeout,clock_timestamp() AS at"
                )
            ).fetchone()
            assert row["timezone"] == "UTC" and row["timeout"] == "7s"
            assert row["at"].utcoffset() == timedelta(0)
    finally:
        await db.pool.close()
