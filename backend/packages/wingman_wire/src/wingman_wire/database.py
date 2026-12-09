"""Service-scoped pools and transaction-local command receipts."""

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi.encoders import jsonable_encoder
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from wingman_wire.errors import ApiError
from wingman_wire.models import Actor
from wingman_wire.settings import Settings

SCHEMA_REVISIONS = {"hangar": 28, "formation": 20, "file_store": 2}


def canonical(value) -> str:
    return json.dumps(jsonable_encoder(value), sort_keys=True, separators=(",", ":"))


def fingerprint(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


async def utc_session(connection):
    # Public structured timestamps use UTC, independent of the operator's server timezone.
    await connection.execute("SET TIME ZONE 'UTC'")
    await connection.commit()


class Database:
    def __init__(self, settings: Settings):
        self.schema = settings.service
        self.pool = AsyncConnectionPool(
            settings.database.dsn().get_secret_value(),
            min_size=settings.database.pool_min,
            max_size=settings.database.pool_max,
            kwargs={"row_factory": dict_row},
            configure=utc_session,
            open=False,
        )

    def table(self, name: str):
        return sql.Identifier(self.schema, name)

    async def open(self) -> None:
        await self.pool.open(wait=True, timeout=10)
        try:
            await self.check_revision()
        except BaseException:
            await self.pool.close()
            raise

    async def check_revision(self) -> None:
        async with self.pool.connection() as connection:
            row = await (
                await connection.execute(
                    sql.SQL("SELECT max(revision) AS revision FROM {}").format(
                        self.table("schema_revision")
                    )
                )
            ).fetchone()
            if row["revision"] != SCHEMA_REVISIONS[self.schema]:
                raise RuntimeError("Incompatible service schema revision")

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncConnection]:
        async with self.pool.connection() as connection, connection.transaction():
            yield connection


class Receipt:
    """Owner state and receipt are committed by the caller's transaction."""

    def __init__(self, database: Database, actor: Actor, operation: str, key: str, request):
        if not key or len(key) > 200:
            raise ApiError(422, "invalid_key", "Idempotency-Key must contain 1–200 characters")
        self.database = database
        self.actor_key = f"{actor.kind}:{actor.id or ''}"
        self.operation = operation
        self.key = key
        self.fingerprint = fingerprint(request)
        self.id = None

    async def lookup(self, connection: AsyncConnection) -> tuple[int, dict] | None:
        """Read a committed result without reserving a command owned by another runtime."""
        row = await (
            await connection.execute(
                sql.SQL(
                    "SELECT * FROM {} WHERE actor_key=%s AND operation=%s AND idempotency_key=%s"
                ).format(self.database.table("operation_receipt")),
                (self.actor_key, self.operation, self.key),
            )
        ).fetchone()
        if row:
            if row["fingerprint"] != self.fingerprint:
                raise ApiError(409, "idempotency_conflict", "Key was used for a different request")
            if row["response_status"] is None:
                raise ApiError(
                    503, "operation_pending", "Operation needs reconciliation", retryable=True
                )
            return row["response_status"], row["response_body"]
        return None

    async def begin(self, connection: AsyncConnection) -> tuple[int, dict] | None:
        lock = hashlib.sha256(
            canonical([self.database.schema, self.actor_key, self.operation, self.key]).encode()
        ).digest()[:8]
        await connection.execute(
            "SELECT pg_advisory_xact_lock(%s)", (int.from_bytes(lock, signed=True),)
        )
        replay = await self.lookup(connection)
        if replay:
            return replay
        self.id = (
            await (
                await connection.execute(
                    sql.SQL(
                        "INSERT INTO {} (actor_key,operation,idempotency_key,fingerprint) "
                        "VALUES (%s,%s,%s,%s) RETURNING id"
                    ).format(self.database.table("operation_receipt")),
                    (self.actor_key, self.operation, self.key, self.fingerprint),
                )
            ).fetchone()
        )["id"]
        return None

    async def finish(self, connection: AsyncConnection, status: int, body: dict) -> None:
        if self.id is None:
            raise RuntimeError("Receipt was not reserved")
        await connection.execute(
            sql.SQL(
                "UPDATE {} SET response_status=%s,response_body=%s,updated_at=now() WHERE id=%s"
            ).format(self.database.table("operation_receipt")),
            (status, Jsonb(jsonable_encoder(body)), self.id),
        )
