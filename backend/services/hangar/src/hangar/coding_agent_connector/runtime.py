"""Lazy node-local provider resources; saved thread identity remains registry-owned."""

import asyncio
from pathlib import Path

from hangar.coding_agent_connector.opencode import OpenCode


class OpenCodeRuntime:
    def __init__(self, *, env=None):
        self._provider = None
        self._lock = asyncio.Lock()
        self.env = env

    async def provider(self, workspace: Path):
        async with self._lock:
            if self._provider is not None and self._provider.rpc.closed:
                await self._provider.close()
                self._provider = None
            if self._provider is None:
                self._provider = await OpenCode.start(workspace, env=self.env)
            return self._provider

    async def bind(self, thread_ref: str, workspace: Path):
        workspace = workspace.resolve(strict=True)
        provider = await self.provider(workspace)
        session = provider.sessions.get(thread_ref)
        if session is None:
            session = await provider.resume_thread(thread_ref, workspace)
        elif session.workspace != workspace:
            raise ValueError("The saved provider thread belongs to another workspace")
        return provider, session

    async def close(self):
        async with self._lock:
            if self._provider is not None:
                await self._provider.close()
                self._provider = None
