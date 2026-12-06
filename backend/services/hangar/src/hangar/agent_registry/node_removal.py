"""Bounded supervised reconciliation of durable cluster membership removals."""

import asyncio
from datetime import datetime
from typing import Literal
from uuid import UUID

from wingman_wire.models import WireModel

from hangar.agent_registry.removal_process import RemovalProcess
from hangar.agent_registry.removal_reservation import prepare


class PendingRemoval(WireModel):
    operation_id: UUID
    node_id: UUID
    state: Literal["pending"]


class RemovedNode(WireModel):
    node_id: UUID
    retired_at: datetime
    retired_coordinator_id: UUID | None
    membership_revision: int


class NodeRemoval:
    def __init__(self, directory, *, transport=None):
        self.directory = directory
        self.database, self.settings = directory.database, directory.settings
        self.process = RemovalProcess(directory, transport=transport)
        self.jobs = {}
        self.wake = asyncio.Event()

    async def remove(self, node_id, request, key, if_match):
        status, body = await prepare(self.directory, node_id, request, key, if_match)
        if status != 202:
            return status, body
        operation_id = UUID(body["operation_id"])
        task = self.start(operation_id)
        self.wake.set()
        if task is not None:
            try:
                return await asyncio.wait_for(asyncio.shield(task), 2)
            except TimeoutError:
                pass
        current = await self.process.read(operation_id)
        return current["response_status"], current["response_body"]

    def start(self, operation_id):
        task = self.jobs.get(operation_id)
        if task is None and len(self.jobs) < 8:
            task = asyncio.create_task(self._advance(operation_id))
            self.jobs[operation_id] = task
            task.add_done_callback(lambda completed: self._forget(operation_id, completed))
        return task

    def _forget(self, operation_id, task):
        self.jobs.pop(operation_id, None)
        if not task.cancelled():
            task.exception()

    async def _advance(self, operation_id):
        async with self.database.transaction() as connection:
            claimed = await (
                await connection.execute(
                    "UPDATE hangar.node_retirement r SET last_attempt_at=clock_timestamp(),"
                    "updated_at=clock_timestamp() FROM hangar.node n "
                    "WHERE r.id=%s AND n.id=r.node_id AND n.cluster_id=%s "
                    "AND r.state_id IN (1,2,4) AND (r.last_attempt_at IS NULL OR "
                    "r.last_attempt_at<clock_timestamp()-interval '2 seconds') RETURNING r.id",
                    (operation_id, self.settings.cluster_id),
                )
            ).fetchone()
        if claimed:
            return await self.process.advance(operation_id)
        row = await self.process.read(operation_id)
        return row["response_status"], row["response_body"]

    async def run(self):
        while True:
            self.wake.clear()
            async with self.database.transaction() as connection:
                rows = await (
                    await connection.execute(
                        "SELECT r.id FROM hangar.node_retirement r "
                        "JOIN hangar.node n ON n.id=r.node_id "
                        "WHERE n.cluster_id=%s AND r.state_id IN (1,2,4) "
                        "AND (r.last_attempt_at IS NULL OR "
                        "r.last_attempt_at<clock_timestamp()-interval '2 seconds') "
                        "ORDER BY r.created_at,r.id LIMIT 8",
                        (self.settings.cluster_id,),
                    )
                ).fetchall()
            for row in rows:
                self.start(row["id"])
            try:
                await asyncio.wait_for(self.wake.wait(), 1)
            except TimeoutError:
                pass

    async def close(self):
        tasks = list(self.jobs.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
