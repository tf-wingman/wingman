"""Bounded pages over durable, expiring read snapshots."""

import base64
import binascii
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg import sql
from psycopg.types.json import Jsonb

from wingman_wire.database import Database, fingerprint
from wingman_wire.errors import ApiError


class Snapshots:
    def __init__(self, database: Database):
        self.database = database

    async def create(self, connection, query, rows, context=None):
        now = datetime.now(UTC)
        await connection.execute(
            sql.SQL("DELETE FROM {} WHERE expires_at < %s").format(
                self.database.table("read_snapshot")
            ),
            (now,),
        )
        return await (
            await connection.execute(
                sql.SQL(
                    "INSERT INTO {} (query_hash,as_of,expires_at,rows,context) "
                    "VALUES (%s,%s,%s,%s,%s) RETURNING *"
                ).format(self.database.table("read_snapshot")),
                (
                    fingerprint(query),
                    now,
                    now + timedelta(minutes=10),
                    Jsonb(jsonable_encoder(rows)),
                    Jsonb(jsonable_encoder(context or {})),
                ),
            )
        ).fetchone()

    async def load(self, connection, snapshot_id: UUID):
        record = await (
            await connection.execute(
                sql.SQL("SELECT * FROM {} WHERE id=%s AND expires_at > now()").format(
                    self.database.table("read_snapshot")
                ),
                (snapshot_id,),
            )
        ).fetchone()
        if record is None:
            raise ApiError(410, "cursor_expired", "Refresh to start a new snapshot")
        return record

    async def page(self, connection, query, rows=None, *, cursor=None, limit=50, context=None):
        if not 1 <= limit <= 100:
            raise ApiError(422, "invalid_limit", "Page size must be between 1 and 100")
        offset = 0
        if cursor:
            try:
                decoded = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                snapshot_id = UUID(decoded["id"])
                offset = decoded["offset"]
                if type(offset) is not int or offset < 0:
                    raise ValueError("Invalid offset")
            except (ValueError, KeyError, TypeError, binascii.Error) as error:
                raise ApiError(422, "invalid_cursor", "Invalid page cursor") from error
            record = await self.load(connection, snapshot_id)
            if record["query_hash"] != fingerprint(query):
                raise ApiError(422, "cursor_query_mismatch", "Cursor belongs to different filters")
        else:
            if rows is None:
                raise ValueError("First page requires projected rows")
            record = await self.create(connection, query, rows, context)
        values = record["rows"]
        end = offset + limit
        next_cursor = None
        if end < len(values):
            next_cursor = base64.urlsafe_b64encode(
                json.dumps({"id": str(record["id"]), "offset": end}).encode()
            ).decode()
        return {
            "items": values[offset:end],
            "next_cursor": next_cursor,
            "as_of": record["as_of"],
            "snapshot": record["id"],
        }
