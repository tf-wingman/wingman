"""Durable desired revisions reconciled with operator-managed TOML."""

import asyncio
import hashlib
import os
import re
import tempfile
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import tomlkit
from fastapi.encoders import jsonable_encoder
from psycopg import sql
from psycopg.types.json import Jsonb

from wingman_wire.database import Database, Receipt, fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.models import ConfigPatch, Setting
from wingman_wire.settings import Settings


def view_etag(body):
    if body.get("drift") is not None:
        return f'"config:{body["target"]["id"]}:{body["revision"]}:{fingerprint(body["drift"])}"'
    return f'"{body["revision"]}"'


def matches_revision(tag, target_id, revision):
    if tag == f'"{revision}"':
        return True
    prefix = re.escape(f'"config:{target_id}:{revision}:')
    return re.fullmatch(prefix + r'[0-9a-f]{64}"', tag) is not None


def write_toml(path: Path, changes: dict) -> None:
    """Replace in the same directory, retaining unrelated keys and comments."""
    path = path.resolve(strict=True)
    original = path.read_text()
    document = tomlkit.parse(original)
    for key, value in changes.items():
        document[key] = value
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            os.fchmod(stream.fileno(), path.stat().st_mode & 0o777)
            stream.write(tomlkit.dumps(document))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class ConfigManager:
    def __init__(self, database: Database, settings: Settings, path: Path):
        self.database = database
        self.settings = settings
        self.path = path
        self.target_id = (
            settings.node_id if settings.service == "hangar" else settings.deployment_id
        )
        self.target = {"service": settings.service, "id": str(self.target_id)}
        self.definitions = self._definitions()

    def _definitions(self) -> dict[str, Setting]:
        definitions = {
            "hangar": [
                Setting(
                    key="heartbeat_interval",
                    label="Heartbeat interval",
                    type="integer",
                    unit="seconds",
                    min=1,
                    max=300,
                    default=30,
                ),
                Setting(
                    key="commander_handles",
                    label="Commander chat handles",
                    type="object",
                    default={},
                ),
            ],
            "formation": [
                Setting(
                    key="dispatch_concurrency",
                    label="Dispatch concurrency",
                    type="integer",
                    unit="turns",
                    min=1,
                    max=256,
                    default=8,
                ),
            ],
            "file_store": [
                Setting(
                    key="preview_byte_cap",
                    label="Preview limit",
                    type="integer",
                    unit="bytes",
                    min=1,
                    max=1048576,
                    default=65536,
                ),
                Setting(
                    key="storage_backend",
                    label="Storage backend",
                    type="string",
                    mutable=False,
                    restart_required=True,
                ),
            ],
        }[self.settings.service]
        return {item.key: item for item in definitions}

    def _initial(self, key):
        if key == "storage_backend":
            return self.settings.storage.backend if self.settings.storage else "disk"
        return getattr(self.settings, key)

    @asynccontextmanager
    async def serialized(self):
        lock = int.from_bytes(hashlib.sha256(str(self.target).encode()).digest()[:8], signed=True)
        async with self.database.pool.connection() as connection:
            await connection.execute("SELECT pg_advisory_lock(%s)", (lock,))
            await connection.commit()
            try:
                yield connection
            finally:
                await connection.rollback()
                await connection.execute("SELECT pg_advisory_unlock(%s)", (lock,))
                await connection.commit()

    async def initialize(self) -> None:
        async with self.serialized() as connection:
            async with connection.transaction():
                await connection.execute(
                    sql.SQL("INSERT INTO {} (id) VALUES (%s) ON CONFLICT DO NOTHING").format(
                        self.database.table("config_target")
                    ),
                    (self.target_id,),
                )
                for key in self.definitions:
                    initial = Jsonb(self._initial(key))
                    await connection.execute(
                        sql.SQL(
                            "INSERT INTO {} (target_id,key,effective,desired) "
                            "VALUES (%s,%s,%s,%s) ON CONFLICT (target_id,key) DO NOTHING"
                        ).format(self.database.table("config_setting")),
                        (self.target_id, key, initial, initial),
                    )
            await self._reconcile(connection, restarting=True)

    async def _rows(self, connection):
        return await (
            await connection.execute(
                sql.SQL("SELECT * FROM {} WHERE target_id=%s ORDER BY key").format(
                    self.database.table("config_setting")
                ),
                (self.target_id,),
            )
        ).fetchall()

    async def _reconcile(self, connection, *, restarting=False):
        async with connection.transaction():
            rows = await self._rows(connection)
        changes = {
            row["key"]: row["desired"]
            for row in rows
            if row["key"] in self.definitions and self.definitions[row["key"]].mutable
        }
        # Reconcile persisted intent after a crash during file replacement.
        write = asyncio.create_task(asyncio.to_thread(write_toml, self.path, changes))
        try:
            await asyncio.shield(write)
        except asyncio.CancelledError:
            # Keep the target lock until an already-running file write finishes.
            await write
            raise
        async with connection.transaction():
            for row in rows:
                key = row["key"]
                definition = self.definitions.get(key)
                if definition is None or not definition.mutable:
                    continue
                pending = definition.restart_required and not restarting
                effective = row["effective"] if pending else row["desired"]
                await connection.execute(
                    sql.SQL(
                        "UPDATE {} SET effective=%s,pending_restart=%s,updated_at=now() WHERE id=%s"
                    ).format(self.database.table("config_setting")),
                    (Jsonb(effective), pending, row["id"]),
                )
                setattr(self.settings, key, effective)
            # A pending receipt stores the accepted revision and its changed keys.
            pending_receipts = await (
                await connection.execute(
                    sql.SQL(
                        "SELECT * FROM {} WHERE operation=%s AND response_status=202 FOR UPDATE"
                    ).format(self.database.table("operation_receipt")),
                    (f"config:{self.target_id}",),
                )
            ).fetchall()
            current = {row["key"]: row for row in await self._rows(connection)}
            for receipt in pending_receipts:
                pending_body = receipt["response_body"]
                body = self._result(pending_body["revision"], pending_body["keys"], current)
                await connection.execute(
                    sql.SQL(
                        "UPDATE {} SET response_status=200,response_body=%s,updated_at=now() "
                        "WHERE id=%s"
                    ).format(self.database.table("operation_receipt")),
                    (Jsonb(jsonable_encoder(body)), receipt["id"]),
                )

    def _result(self, revision, keys, rows):
        return {
            "target": self.target,
            "revision": revision,
            "results": [
                {
                    "key": key,
                    "state": "pending_restart" if rows[key]["pending_restart"] else "applied",
                    "effective": rows[key]["effective"],
                    "pending": rows[key]["desired"] if rows[key]["pending_restart"] else None,
                }
                for key in keys
            ],
            "observed_at": datetime.now(UTC),
        }

    async def read(self, *, node_id=None):
        if node_id is not None and node_id != self.target_id:
            raise ApiError(503, "node_unreachable", "Target node is unavailable", retryable=True)
        async with self.database.transaction() as connection:
            target = await (
                await connection.execute(
                    sql.SQL("SELECT revision FROM {} WHERE id=%s FOR SHARE").format(
                        self.database.table("config_target")
                    ),
                    (self.target_id,),
                )
            ).fetchone()
            rows = await self._rows(connection)
        settings = []
        for row in rows:
            definition = self.definitions.get(row["key"])
            if definition:
                settings.append(
                    definition.model_copy(
                        update={
                            "effective": row["effective"],
                            "pending": row["desired"]
                            if row["pending_restart"] or row["desired"] != row["effective"]
                            else None,
                        }
                    ).model_dump(mode="json")
                )
        settings.append(
            {
                "key": "database",
                "label": "Database connection",
                "type": "secret",
                "mutable": False,
                "configured": True,
                "restart_required": True,
            }
        )
        return {
            "target": self.target,
            "revision": target["revision"],
            "settings": settings,
            "observed_at": datetime.now(UTC),
            "drift": None,
        }

    def validate(self, changes):
        errors = []
        for key, value in changes.items():
            definition = self.definitions.get(key)
            if definition is None or not definition.mutable:
                errors.append(
                    {"path": f"changes.{key}", "reason": "Setting is read-only or unknown"}
                )
            elif definition.type == "integer" and (
                type(value) is not int or not definition.min <= value <= definition.max
            ):
                errors.append({"path": f"changes.{key}", "reason": "Integer is outside its bounds"})
            elif definition.type == "object" and (
                not isinstance(value, dict)
                or any(
                    platform not in ("telegram", "discord") or not isinstance(handle, str)
                    for platform, handle in value.items()
                )
            ):
                errors.append(
                    {"path": f"changes.{key}", "reason": "Expected platform/handle mapping"}
                )
        if errors:
            raise ApiError(422, "invalid_settings", "Config patch was rejected", fields=errors)

    async def patch(self, patch: ConfigPatch, key: str, precondition: str):
        if patch.target.model_dump(mode="json") != self.target:
            raise ApiError(422, "wrong_target", "Configuration target does not match this node")
        receipt = Receipt(
            self.database,
            patch.actor,
            f"config:{self.target_id}",
            key,
            {"body": patch.model_dump(mode="json"), "if_match": precondition},
        )
        async with self.serialized() as connection:
            # Resolve a previous committed intent before admitting another revision.
            await self._reconcile(connection)
            async with connection.transaction():
                replay = await receipt.begin(connection)
                if replay:
                    return replay
                target = await (
                    await connection.execute(
                        sql.SQL("SELECT revision FROM {} WHERE id=%s FOR UPDATE").format(
                            self.database.table("config_target")
                        ),
                        (self.target_id,),
                    )
                ).fetchone()
                revision = target["revision"]
                if not matches_revision(precondition, self.target_id, revision):
                    raise ApiError(
                        412,
                        "stale_revision",
                        "Config changed since it was read",
                        current_revision=revision,
                    )
                self.validate(patch.changes)
                revision += 1
                await connection.execute(
                    sql.SQL("UPDATE {} SET revision=%s,updated_at=now() WHERE id=%s").format(
                        self.database.table("config_target")
                    ),
                    (revision, self.target_id),
                )
                for setting, value in patch.changes.items():
                    await connection.execute(
                        sql.SQL(
                            "UPDATE {} SET desired=%s,updated_at=now() "
                            "WHERE target_id=%s AND key=%s"
                        ).format(self.database.table("config_setting")),
                        (Jsonb(value), self.target_id, setting),
                    )
                await connection.execute(
                    sql.SQL(
                        "INSERT INTO {} (target_id,revision,actor,changes) VALUES (%s,%s,%s,%s)"
                    ).format(self.database.table("config_change")),
                    (
                        self.target_id,
                        revision,
                        Jsonb(patch.actor.model_dump(mode="json")),
                        Jsonb(patch.changes),
                    ),
                )
                pending = {
                    "operation_id": str(receipt.id),
                    "state": "pending",
                    "target": self.target,
                    "revision": revision,
                    "keys": list(patch.changes),
                }
                await receipt.finish(connection, 202, pending)
            try:
                await self._reconcile(connection)
            except OSError:
                return 202, pending
            async with connection.transaction():
                record = await (
                    await connection.execute(
                        sql.SQL("SELECT response_status,response_body FROM {} WHERE id=%s").format(
                            self.database.table("operation_receipt")
                        ),
                        (receipt.id,),
                    )
                ).fetchone()
            return record["response_status"], record["response_body"]
