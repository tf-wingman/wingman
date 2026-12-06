"""Supervise platform accounts, pending file transfers, linear user turns and chat output."""

import asyncio

import psycopg
from psycopg_pool import PoolTimeout
from wingman_wire.errors import ApiError

from hangar.agent_harness.turn import CommanderText
from hangar.chat_adapter.account import Account
from hangar.chat_adapter.inbox import next_ready
from hangar.chat_adapter.ingress import Ingress
from hangar.chat_adapter.outgoing import Outgoing
from hangar.chat_adapter.transfer import Transfer


class ChatService:
    def __init__(
        self, database, settings, harness, *, factory=None, poll_interval=1, transport=None
    ):
        self.database, self.settings, self.harness = database, settings, harness
        self.poll_interval = poll_interval
        self.wake = asyncio.Event()
        self.adapters, self.jobs = {}, {}
        self.ingress = Ingress(database, settings, on_commit=self.wake.set)
        self.outgoing = Outgoing(database, settings, harness.files, self.adapters)
        self.transfers = Transfer(database, settings, harness.files, transport=transport)
        self.accounts = [
            Account(self, config, **({"factory": factory} if factory else {}))
            for config in settings.chat_accounts
        ]
        self.file_capacity, self.send_capacity = asyncio.Semaphore(8), asyncio.Semaphore(8)

    async def dispatch(self, message_id, instance_id):
        async with self.database.transaction() as connection:
            original = await next_ready(connection, instance_id)
        if not original or original["id"] != message_id:
            return
        request = CommanderText(
            request_id=message_id,
            instance_id=instance_id,
            text=original["text"],
            attachments=original["attachments"],
            source_message_id=message_id,
        )
        try:
            await self.harness.commander_text(request)
        except ApiError as error:
            async with self.database.transaction() as connection:
                await connection.execute(
                    "UPDATE hangar.inbound_delivery "
                    "SET retry_at=clock_timestamp()+interval '1 second',"
                    "error_code=%s,updated_at=clock_timestamp() WHERE message_id=%s AND state_id=2",
                    (error.body.code, message_id),
                )

    async def send(self, message_id):
        async with self.send_capacity:
            try:
                await self.outgoing.process(message_id)
            finally:
                # Any abandoned claim is evidence to inspect, never permission to resend.
                await self.outgoing.recover(message_id)

    async def transfer(self, message_id, account_id):
        async with self.file_capacity:
            adapter = self.adapters.get(account_id)
            if adapter:
                await self.transfers.process(message_id, adapter)

    def start(self, kind, record_id, operation):
        key = kind, record_id
        if key in self.jobs:
            operation.close()
            return
        task = asyncio.create_task(operation)
        self.jobs[key] = task
        task.add_done_callback(lambda done: self.finished(key, done))

    def finished(self, key, task):
        self.jobs.pop(key, None)
        if not task.cancelled():
            task.exception()
        self.wake.set()

    async def tick(self):
        async with self.database.transaction() as connection:
            files = await (
                await connection.execute(
                    "SELECT m.id,m.account_id FROM hangar.inbound_message m "
                    "JOIN hangar.inbound_delivery d ON d.message_id=m.id "
                    "JOIN hangar.agent_instance a ON a.id=m.instance_id "
                    "WHERE a.node_id=%s AND d.state_id=1 AND "
                    "(d.retry_at IS NULL OR d.retry_at<=clock_timestamp()) "
                    "ORDER BY m.arrival_sequence,m.id LIMIT 100",
                    (self.settings.node_id,),
                )
            ).fetchall()
            ready = await (
                await connection.execute(
                    "SELECT m.id,m.instance_id FROM hangar.inbound_message m "
                    "JOIN hangar.inbound_delivery d ON d.message_id=m.id "
                    "JOIN hangar.agent_instance a ON a.id=m.instance_id "
                    "WHERE a.node_id=%s AND a.ended_at IS NULL AND d.state_id=2 "
                    "AND (d.retry_at IS NULL OR d.retry_at<=clock_timestamp()) AND NOT EXISTS ("
                    "SELECT 1 FROM hangar.inbound_message p JOIN hangar.inbound_delivery pd "
                    "ON pd.message_id=p.id WHERE p.instance_id=m.instance_id "
                    "AND p.arrival_sequence<m.arrival_sequence AND pd.state_id<>3) "
                    "ORDER BY m.arrival_sequence,m.id LIMIT 100",
                    (self.settings.node_id,),
                )
            ).fetchall()
            output = await (
                await connection.execute(
                    "SELECT m.id FROM hangar.outgoing_message m "
                    "JOIN hangar.agent_instance a ON a.id=m.instance_id WHERE a.node_id=%s "
                    "AND m.state_id IN (1,2) AND (NOT EXISTS (SELECT 1 FROM hangar.outgoing_part p "
                    "WHERE p.message_id=m.id) OR EXISTS (SELECT 1 FROM hangar.outgoing_part p "
                    "WHERE p.message_id=m.id AND (p.state_id=2 OR (p.state_id=1 "
                    "AND (p.retry_at IS NULL OR p.retry_at<=clock_timestamp()))))) "
                    "ORDER BY m.created_at,m.id LIMIT 100",
                    (self.settings.node_id,),
                )
            ).fetchall()
        for row in files:
            if row["account_id"] in self.adapters:
                self.start("file", row["id"], self.transfer(row["id"], row["account_id"]))
        for row in ready:
            self.start("input", row["id"], self.dispatch(row["id"], row["instance_id"]))
        for row in output:
            self.start("output", row["id"], self.send(row["id"]))

    async def pump(self):
        while True:
            self.wake.clear()
            try:
                await self.tick()
            except psycopg.Error, PoolTimeout:
                pass
            try:
                await asyncio.wait_for(self.wake.wait(), self.poll_interval)
            except TimeoutError:
                pass

    async def run(self):
        await self.outgoing.recover()
        async with asyncio.TaskGroup() as group:
            group.create_task(self.ingress.run())
            group.create_task(self.pump())
            for account in self.accounts:
                group.create_task(account.run())

    async def close(self):
        self.ingress.close()
        jobs = list(self.jobs.values())
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
