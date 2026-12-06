"""A persisted removal keeps its request identity and cannot rewind a recorded outcome."""

import psycopg
import pytest
from test_node_commands import commands as commands
from wingman_wire.database import Receipt
from wingman_wire.models import Actor


async def test_removal_request_and_completed_release_are_immutable(commands, database):
    async with commands.database.transaction() as connection:
        receipt = Receipt(commands.database, Actor(kind="commander"), "remove_node", "remove", {})
        assert await receipt.begin(connection) is None
        row = await (
            await connection.execute(
                "INSERT INTO hangar.node_retirement "
                "(node_id,operation_receipt_id,membership_revision) VALUES (%s,%s,1) RETURNING id",
                (commands.settings.node_id, receipt.id),
            )
        ).fetchone()
        operation_id = row["id"]
        await connection.execute(
            "UPDATE hangar.node SET removal_operation_id=%s,spawning_fenced=true WHERE id=%s",
            (operation_id, commands.settings.node_id),
        )
        await receipt.finish(connection, 202, {"operation_id": str(operation_id)})
    for query in (
        "UPDATE hangar.node_retirement SET membership_revision=2",
        "UPDATE hangar.node_retirement SET state_id=5,"
        "committed_at=clock_timestamp(),committed_revision=2",
    ):
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(query)
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.node_retirement SET state_id=2,failure_status=409,"
            "failure_body='{}'::jsonb"
        )
        connection.execute("UPDATE hangar.node_retirement SET state_id=3")
    for query in (
        "UPDATE hangar.node_retirement SET state_id=1,failure_status=NULL,failure_body=NULL",
        'UPDATE hangar.node_retirement SET failure_body=\'{"code":"changed"}\'::jsonb',
        "DELETE FROM hangar.node_retirement",
    ):
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(query)
