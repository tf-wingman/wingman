"""Create once, bind immediately, and reconcile known threads after process restart."""

import asyncio
import hashlib
from contextlib import asynccontextmanager
from pathlib import Path

from psycopg.types.json import Jsonb
from wingman_wire.models import ErrorBody

from hangar.agent_registry.instances import InstanceDirectory
from hangar.agent_registry.lifecycle import record_thread_loss
from hangar.coding_agent_connector.opencode import ThreadMissing, UnsupportedSetting
from hangar.conversation.record import EntryDraft, append


class InstanceCreation:
    def __init__(self, database, settings, runtime):
        self.database = database
        self.settings = settings
        self.runtime = runtime
        self.directory = InstanceDirectory(settings)
        self.capacity = asyncio.Semaphore(max(1, min(4, settings.database.pool_max // 2)))

    @asynccontextmanager
    async def claim(self, instance_id):
        key = int.from_bytes(
            hashlib.sha256(f"instance-runtime:{instance_id}".encode()).digest()[:8], signed=True
        )
        async with self.database.pool.connection() as connection:
            locked = None
            try:
                locked = await (
                    await connection.execute("SELECT pg_try_advisory_lock(%s) AS locked", (key,))
                ).fetchone()
                await connection.commit()
                yield connection if locked["locked"] else None
            finally:
                await connection.rollback()
                if locked is None or locked["locked"]:
                    await connection.execute("SELECT pg_advisory_unlock(%s)", (key,))
                    await connection.commit()

    async def result(self, connection, job, status, body):
        await connection.execute(
            "UPDATE hangar.operation_receipt SET response_status=%s,response_body=%s,"
            "updated_at=now() "
            "WHERE id=%s",
            (status, Jsonb(body), job["operation_receipt_id"]),
        )
        return status, body

    async def condition(self, connection, job, code, *, terminal=False, field=None):
        async with connection.transaction():
            if job["failure_code"] == code:
                receipt = await (
                    await connection.execute(
                        "SELECT response_status,response_body FROM hangar.operation_receipt "
                        "WHERE id=%s",
                        (job["operation_receipt_id"],),
                    )
                ).fetchone()
                return receipt["response_status"], receipt["response_body"]
            # Repeated recovery records one condition until new evidence changes it.
            if code == "thread_lost":
                await record_thread_loss(connection, job["instance_id"], self.settings.node_id)
            elif job["failure_code"] != code:
                await append(
                    connection,
                    job["conversation_id"],
                    EntryDraft(
                        kind="error",
                        actor={"kind": "system"},
                        text={
                            "creation_uncertain": "Thread creation is awaiting confirmation.",
                            "provider_unavailable": "The coding tool is unavailable.",
                            "thread_lost": "The saved coding-tool thread could not be found.",
                            "unsupported_setting": "The coding tool rejected an instance setting.",
                        }[code],
                        attachments=[],
                    ),
                )
            await connection.execute(
                "UPDATE hangar.instance_creation SET failure_code=%s,updated_at=now() WHERE id=%s",
                (code, job["creation_id"]),
            )
            status = 6 if terminal else 5 if job["attempted_at"] else 1
            if code != "thread_lost":
                await connection.execute(
                    "UPDATE hangar.agent_instance SET status_id=%s,revision=revision+1,"
                    "ended_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END,"
                    "end_reason=CASE WHEN %s THEN %s ELSE NULL END,observed_at=clock_timestamp(),"
                    "updated_at=clock_timestamp() WHERE id=%s",
                    (status, terminal, terminal, code, job["instance_id"]),
                )
            if terminal:
                body = ErrorBody(
                    code=code,
                    message="The instance could not become ready",
                    fields=[
                        {
                            "path": field,
                            "reason": "Setting is unavailable from the installed coding tool",
                        }
                    ]
                    if field
                    else [],
                    blockers=[
                        {
                            "kind": "ended_instance",
                            "id": str(job["instance_id"]),
                            "label": job["label"],
                        }
                    ],
                )
                return await self.result(connection, job, 422, body.model_dump(mode="json"))
            body = await self.directory.read(connection, job["instance_id"])
            return await self.result(connection, job, 202, body)

    async def process(self, instance_id):
        async with self.capacity:
            return await self._process(instance_id)

    async def _process(self, instance_id):
        async with self.claim(instance_id) as connection:
            if connection is None:
                return None
            async with connection.transaction():
                job = await (
                    await connection.execute(
                        "SELECT c.id AS creation_id,c.operation_receipt_id,c.attempted_at,"
                        "c.confirmed_at,"
                        "c.failure_code,a.id AS instance_id,a.label,a.workspace,a.model,a.effort,"
                        "a.ended_at,n.spawning_fenced,n.deleted_at,v.id AS conversation_id,"
                        "b.provider_thread_ref FROM hangar.instance_creation c "
                        "JOIN hangar.agent_instance a ON a.id=c.instance_id "
                        "JOIN hangar.node n ON n.id=a.node_id "
                        "JOIN hangar.conversation v ON v.instance_id=a.id "
                        "LEFT JOIN hangar.thread_binding b ON b.instance_id=a.id "
                        "WHERE a.id=%s AND a.node_id=%s AND a.cluster_id=%s",
                        (instance_id, self.settings.node_id, self.settings.cluster_id),
                    )
                ).fetchone()
                if (
                    not job
                    or job["confirmed_at"]
                    or job["ended_at"]
                    or job["spawning_fenced"]
                    or job["deleted_at"]
                ):
                    return None
            if job["attempted_at"] and not job["provider_thread_ref"]:
                return await self.condition(connection, job, "creation_uncertain")
            workspace = Path(job["workspace"])
            try:
                if job["provider_thread_ref"]:
                    provider, session = await self.runtime.bind(
                        job["provider_thread_ref"], workspace
                    )
                else:
                    provider = await self.runtime.provider(workspace)
                    # This commit precedes the first operation that can create a native thread.
                    async with connection.transaction():
                        row = await (
                            await connection.execute(
                                "UPDATE hangar.instance_creation "
                                "SET attempted_at=clock_timestamp(),"
                                "updated_at=clock_timestamp() WHERE id=%s AND attempted_at IS NULL "
                                "RETURNING attempted_at",
                                (job["creation_id"],),
                            )
                        ).fetchone()
                        job["attempted_at"] = row["attempted_at"]
                    session = await provider.create_thread(workspace)
                    async with connection.transaction():
                        await connection.execute(
                            "INSERT INTO hangar.thread_binding "
                            "(instance_id,node_id,connector_id,provider_thread_ref) "
                            "VALUES (%s,%s,1,%s)",
                            (instance_id, self.settings.node_id, session.thread_id),
                        )
                    job["provider_thread_ref"] = session.thread_id
                effective = await provider.settings(
                    session, model=job["model"], effort=job["effort"]
                )
                if not effective.get("model") or not effective.get("effort"):
                    raise ValueError("Coding tool did not confirm its settings")
            except ThreadMissing:
                return await self.condition(connection, job, "thread_lost", terminal=True)
            except UnsupportedSetting as error:
                return await self.condition(
                    connection, job, "unsupported_setting", terminal=True, field=error.field
                )
            except Exception:
                # An ambiguous native create is held. A saved thread may safely be reconnected;
                # neither condition permits replacing it with a newly created thread.
                return await self.condition(
                    connection,
                    job,
                    "creation_uncertain" if job["attempted_at"] else "provider_unavailable",
                )
            async with connection.transaction():
                await connection.execute(
                    "UPDATE hangar.instance_creation "
                    "SET confirmed_at=clock_timestamp(),failure_code=NULL,"
                    "updated_at=clock_timestamp() WHERE id=%s",
                    (job["creation_id"],),
                )
                await connection.execute(
                    "UPDATE hangar.agent_instance "
                    "SET status_id=2,model=%s,effort=%s,revision=revision+1,"
                    "observed_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=%s",
                    (effective["model"], effective["effort"], instance_id),
                )
                model = effective["model"]
                await connection.execute(
                    "INSERT INTO hangar.connector_observation "
                    "(node_id,connector_id,supported_settings,capabilities) VALUES (%s,1,%s,%s)",
                    (
                        self.settings.node_id,
                        Jsonb([{"model": model, "efforts": sorted(session.choices("effort"))}]),
                        Jsonb(
                            {
                                "agent": provider.info.get("agentInfo"),
                                "agent_capabilities": provider.info.get("agentCapabilities", {}),
                                "steering": (
                                    (provider.info.get("_meta") or {}).get("steering") or {}
                                ).get("supported", False),
                                "models_offered": sorted(session.choices("model")),
                            }
                        ),
                    ),
                )
                body = await self.directory.read(connection, instance_id)
                return await self.result(connection, job, 201, body)
