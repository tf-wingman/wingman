"""A configured local Administrator owns one verified platform account."""

import asyncio

import psycopg
from psycopg_pool import PoolTimeout

from hangar.chat_adapter.discord import Discord
from hangar.chat_adapter.inbox import bind_account
from hangar.chat_adapter.telegram import Telegram
from hangar.chat_adapter.transport import TransportError


def transport(config):
    Adapter = Telegram if config.platform == "telegram" else Discord
    return Adapter(config.token())


class Account:
    def __init__(self, service, config, *, factory=transport, retry_delay=2):
        self.service, self.config, self.factory = service, config, factory
        self.retry_delay = retry_delay
        self.account_id = None
        self.state, self.error_code = "connecting", None

    async def eligible(self):
        async with self.service.database.transaction() as connection:
            row = await (
                await connection.execute(
                    "SELECT a.id FROM hangar.agent_instance a JOIN hangar.node n ON n.id=a.node_id "
                    "WHERE a.id=%s AND a.node_id=%s AND a.cluster_id=%s "
                    "AND a.base_group_id IN (1,2) "
                    "AND a.ended_at IS NULL AND n.deleted_at IS NULL AND NOT n.spawning_fenced",
                    (
                        self.config.instance_id,
                        self.service.settings.node_id,
                        self.service.settings.cluster_id,
                    ),
                )
            ).fetchone()
        if not row:
            raise TransportError("chat_instance_unavailable", retryable=True)

    async def observe(self, state, code=None):
        self.state, self.error_code = state, code
        if self.account_id:
            async with self.service.database.transaction() as connection:
                await connection.execute(
                    "INSERT INTO hangar.chat_account_state (account_id,state,error_code) "
                    "VALUES (%s,%s,%s) ON CONFLICT (account_id) DO UPDATE SET state=EXCLUDED.state,"
                    "error_code=EXCLUDED.error_code,observed_at=clock_timestamp(),updated_at=clock_timestamp()",
                    (self.account_id, state, code),
                )

    async def checkpoint(self, cursor):
        async with self.service.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.chat_account_state SET cursor=GREATEST(cursor,%s),"
                "state='online',error_code=NULL,observed_at=clock_timestamp(),"
                "updated_at=clock_timestamp() "
                "WHERE account_id=%s",
                (cursor, self.account_id),
            )
        self.state, self.error_code = "online", None

    async def monitor(self, adapter):
        while True:
            ready = getattr(adapter, "connected", None)
            if ready is not None:
                try:
                    await self.observe("online" if ready.is_set() else "connecting")
                except psycopg.Error, PoolTimeout:
                    pass
            await asyncio.sleep(max(1, min(self.service.settings.heartbeat_interval, 30)))

    async def run(self):
        while True:
            adapter = monitor = None
            delay = self.retry_delay
            try:
                await self.eligible()
                adapter = self.factory(self.config)
                if await adapter.identity() != self.config.external_account_id:
                    raise TransportError("platform_account_mismatch")
                self.account_id = await bind_account(
                    self.service.database,
                    self.service.settings,
                    self.config.instance_id,
                    self.config.platform,
                    self.config.external_account_id,
                )
                adapter.account_id = self.account_id
                await self.observe("connecting")
                self.service.adapters[self.account_id] = adapter
                self.service.wake.set()
                async with self.service.database.transaction() as connection:
                    row = await (
                        await connection.execute(
                            "SELECT cursor FROM hangar.chat_account_state WHERE account_id=%s",
                            (self.account_id,),
                        )
                    ).fetchone()
                monitor = asyncio.create_task(self.monitor(adapter))
                await adapter.listen(
                    self.service.ingress.accept, cursor=row["cursor"], checkpoint=self.checkpoint
                )
                raise TransportError("platform_disconnected", retryable=True)
            except asyncio.CancelledError:
                try:
                    await self.observe("offline")
                except Exception:
                    self.state = "offline"
                raise
            except TransportError as error:
                self.state, self.error_code = "error", error.code
                delay = max(self.retry_delay, error.retry_after or 0) if error.retryable else 30
            except ValueError:
                self.state, self.error_code = "error", "chat_credentials_unconfigured"
            except Exception:
                self.state, self.error_code = "error", "chat_account_unavailable"
            finally:
                if self.account_id and self.service.adapters.get(self.account_id) is adapter:
                    self.service.adapters.pop(self.account_id, None)
                if monitor:
                    monitor.cancel()
                    await asyncio.gather(monitor, return_exceptions=True)
                if adapter:
                    await adapter.close()
            try:
                await self.observe(self.state, self.error_code)
            except Exception:
                pass
            await asyncio.sleep(delay)
