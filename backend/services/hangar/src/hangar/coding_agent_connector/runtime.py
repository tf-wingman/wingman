"""Lazy node-local provider resources; saved thread identity remains registry-owned."""

import asyncio
from contextlib import AsyncExitStack
from pathlib import Path

from hangar.coding_agent_connector.claude import ClaudeCode
from hangar.coding_agent_connector.codex import Codex
from hangar.coding_agent_connector.opencode import OpenCode

CONNECTOR_IDS = {"opencode": 1, "codex": 2, "claude_code": 3}
PROVIDERS = {1: OpenCode, 2: Codex, 3: ClaudeCode}


class ConnectorRuntime:
    def __init__(self, *, env=None):
        self._providers = {}
        self._locks = {connector_id: asyncio.Lock() for connector_id in PROVIDERS}
        self.env = env
        self.on_text = None
        self.on_work = None
        self.on_request = None

    async def provider(self, workspace: Path, *, connector_id=1):
        if connector_id not in PROVIDERS:
            raise ValueError("The runtime has not qualified this connector")
        async with self._locks[connector_id]:
            provider = self._providers.get(connector_id)
            if provider is not None and provider.rpc.closed:
                await provider.close()
                self._providers.pop(connector_id)
                provider = None
            if provider is None:
                forms = {"enable_forms": True} if self.on_request and connector_id in (1, 3) else {}
                provider = await PROVIDERS[connector_id].start(workspace, env=self.env, **forms)
                provider.on_text = self.on_text
                provider.on_work = self.on_work
                if self.on_request:
                    provider.on_request = self.on_request
                    provider.rpc.on_request = provider.request
                self._providers[connector_id] = provider
            return provider

    async def bind(self, thread_ref: str, workspace: Path, *, connector_id=1):
        workspace = workspace.resolve(strict=True)
        provider = await self.provider(workspace, connector_id=connector_id)
        session = provider.sessions.get(thread_ref)
        if session is None:
            session = await provider.resume_thread(thread_ref, workspace)
        elif session.workspace != workspace:
            raise ValueError("The saved provider thread belongs to another workspace")
        return provider, session

    async def close(self):
        async with AsyncExitStack() as stack:
            for lock in self._locks.values():
                await stack.enter_async_context(lock)
            providers, self._providers = self._providers, {}
            await asyncio.gather(*(provider.close() for provider in providers.values()))


# Existing users of the default OpenCode runtime keep the same public entry point.
OpenCodeRuntime = ConnectorRuntime
