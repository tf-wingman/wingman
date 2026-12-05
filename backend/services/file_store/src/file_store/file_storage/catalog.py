"""Publication records, alias reconciliation and immutable catalog reads."""

from datetime import UTC, datetime, timedelta

from psycopg import sql
from wingman_wire.database import Database
from wingman_wire.errors import ApiError

from file_store.file_storage.preview import detect_media
from file_store.file_storage.storage import StagedUpload, Storage, disk_io

CATALOG_SELECT = """
    SELECT f.hash, f.bytes, f.media_type, f.first_stored_at, a.code AS availability,
           COALESCE(names.display_name, f.hash) AS display_name,
           COALESCE(names.alias_count, 0) AS alias_count
    FROM file_store.stored_file f
    JOIN file_store.availability a ON a.id = f.availability_id
    LEFT JOIN LATERAL (
        SELECT min(filename COLLATE "C") AS display_name,
               count(DISTINCT filename) AS alias_count
        FROM file_store.attachment_alias WHERE stored_file_id = f.id
    ) names ON true
"""


class Catalog:
    def __init__(self, database: Database, storage: Storage):
        self.database = database
        self.storage = storage

    async def publish(self, upload: StagedUpload, hash: str, hint: str | None):
        async with self.database.transaction() as connection:
            await connection.execute(
                "SELECT pg_advisory_xact_lock(%s)",
                (int.from_bytes(bytes.fromhex(hash)[:8], signed=True),),
            )
            previous = await (
                await connection.execute(
                    "SELECT id FROM file_store.stored_file WHERE hash=%s", (hash,)
                )
            ).fetchone()
            await disk_io(self.storage.publish, upload, hash)
            media_type = detect_media(upload.prefix, hint)
            await connection.execute(
                "INSERT INTO file_store.stored_file "
                "(hash,bytes,media_type,backend_locator,availability_id) VALUES (%s,%s,%s,%s,1) "
                "ON CONFLICT (hash) DO UPDATE SET availability_id=1,updated_at=now()",
                (hash, upload.bytes, media_type, self.storage.locator(hash)),
            )
        return (200 if previous else 201), {
            "hash": hash,
            "algorithm": "sha256",
            "bytes": upload.bytes,
            "availability": "available",
        }

    async def get(self, hash: str):
        async with self.database.transaction() as connection:
            row = await (
                await connection.execute(CATALOG_SELECT + " WHERE f.hash=%s", (hash,))
            ).fetchone()
        if row is None:
            raise ApiError(404, "unknown_file", "File hash is unknown")
        return row

    async def ensure_available(self, row):
        try:
            size = await disk_io(self.storage.size, row["hash"])
            available = size == row["bytes"]
        except FileNotFoundError:
            available = False
        if available != (row["availability"] == "available"):
            async with self.database.transaction() as connection:
                await connection.execute(
                    "UPDATE file_store.stored_file SET availability_id=%s,updated_at=now() "
                    "WHERE hash=%s",
                    (1 if available else 2, row["hash"]),
                )
        if not available:
            raise ApiError(
                503, "original_unavailable", "Stored original is unavailable", retryable=True
            )

    async def open(self, row):
        await self.ensure_available(row)
        try:
            return await disk_io(self.storage.open, row["hash"])
        except FileNotFoundError as error:
            raise ApiError(
                503, "original_unavailable", "Stored original is unavailable", retryable=True
            ) from error

    async def names(self, connection, hash):
        return await (
            await connection.execute(
                'SELECT DISTINCT a.filename COLLATE "C" AS filename '
                "FROM file_store.attachment_alias a JOIN file_store.stored_file f "
                'ON f.id=a.stored_file_id WHERE f.hash=%s ORDER BY filename COLLATE "C"',
                (hash,),
            )
        ).fetchall()

    async def reconcile_aliases(self):
        async with self.database.transaction() as connection:
            for owner in ("hangar", "formation"):
                relation = f"{owner}.attachment_reference"
                present = await (
                    await connection.execute("SELECT to_regclass(%s) AS relation", (relation,))
                ).fetchone()
                if present["relation"] is None:
                    continue
                await connection.execute(
                    sql.SQL(
                        "INSERT INTO file_store.attachment_alias "
                        "(stored_file_id,source_owner,source_reference_id,filename) "
                        "SELECT f.id,%s,r.id,r.filename FROM {} r "
                        "JOIN file_store.stored_file f ON f.hash=r.hash "
                        "ON CONFLICT (source_owner,source_reference_id) DO UPDATE "
                        "SET stored_file_id=excluded.stored_file_id,filename=excluded.filename,"
                        "updated_at=now() WHERE "
                        "(attachment_alias.stored_file_id,attachment_alias.filename) "
                        "IS DISTINCT FROM (excluded.stored_file_id,excluded.filename)"
                    ).format(sql.Identifier(owner, "attachment_reference")),
                    (owner,),
                )

    async def list(self, connection, filters):
        clauses, values = [], []
        for key, condition in (
            ("hash_prefix", "f.hash LIKE %s"),
            ("media_type", "f.media_type=%s"),
            ("availability", "a.code=%s"),
            ("stored_from", "f.first_stored_at >= %s"),
            ("stored_until", "f.first_stored_at < %s"),
        ):
            value = filters.get(key)
            if value is not None:
                clauses.append(condition)
                values.append(value + "%" if key == "hash_prefix" else value)
        if filters.get("name"):
            clauses.append(
                "EXISTS (SELECT 1 FROM file_store.attachment_alias alias "
                "WHERE alias.stored_file_id=f.id "
                "AND position(lower(%s) in lower(alias.filename)) > 0)"
            )
            values.append(filters["name"])
        ordering = {
            "first_stored_at": "f.first_stored_at ASC,f.hash ASC",
            "-first_stored_at": "f.first_stored_at DESC,f.hash ASC",
            "bytes": "f.bytes ASC,f.hash ASC",
            "-bytes": "f.bytes DESC,f.hash ASC",
        }[filters["sort"]]
        query = CATALOG_SELECT
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        return await (await connection.execute(query + " ORDER BY " + ordering, values)).fetchall()

    async def metrics(self):
        today = datetime.now(UTC).date()
        start = today - timedelta(days=6)
        async with self.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            totals = await (
                await connection.execute(
                    "SELECT count(*) AS object_count,COALESCE(sum(bytes),0) AS logical_bytes,"
                    "count(*) FILTER (WHERE availability_id=1) AS available_originals "
                    "FROM file_store.stored_file"
                )
            ).fetchone()
            days = await (
                await connection.execute(
                    "SELECT (first_stored_at AT TIME ZONE 'UTC')::date AS date,count(*) AS count "
                    "FROM file_store.stored_file WHERE first_stored_at >= %s "
                    "GROUP BY 1 ORDER BY 1",
                    (datetime.combine(start, datetime.min.time(), UTC),),
                )
            ).fetchall()
        counts = {row["date"]: row["count"] for row in days}
        now = datetime.now(UTC)
        daily = []
        for offset in range(7):
            day = start + timedelta(days=offset)
            daily.append(
                {
                    "date": day,
                    "metrics": [
                        self._metric("new_objects", counts.get(day, 0), "objects", now, day)
                    ],
                }
            )
        return {
            "metrics": [
                self._metric(
                    code, int(value), "bytes" if code == "logical_bytes" else "objects", now
                )
                for code, value in totals.items()
            ],
            "daily": daily,
            "as_of": now,
        }

    @staticmethod
    def _metric(code, value, unit, observed_at, day=None):
        filters = {}
        if code == "available_originals":
            filters["availability"] = "available"
        if day is not None:
            filters["stored_from"] = datetime.combine(day, datetime.min.time(), UTC).isoformat()
            filters["stored_until"] = datetime.combine(
                day + timedelta(days=1), datetime.min.time(), UTC
            ).isoformat()
        return {
            "code": code,
            "value": value,
            "unit": unit,
            "state": "measured",
            "observed_at": observed_at,
            "window_start": datetime.combine(day, datetime.min.time(), UTC) if day else None,
            "window_end": datetime.combine(day + timedelta(days=1), datetime.min.time(), UTC)
            if day
            else None,
            "reporting_count": None,
            "eligible_count": None,
            "drill_down": {"route": "/files", "query": filters},
        }
