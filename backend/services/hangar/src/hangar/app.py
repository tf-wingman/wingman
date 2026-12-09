"""Independent hangar HTTP entry point."""

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings

from hangar import commander
from hangar.agent_harness import api as coding_api
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_registry import api as catalog_api
from hangar.agent_registry import connector_api, instance_api, node_api
from hangar.agent_registry.instance_commands import InstanceCommands
from hangar.agent_registry.node_commands import NodeCommands
from hangar.agent_registry.node_observer import NodeObserver
from hangar.agent_registry.node_removal import NodeRemoval
from hangar.agent_registry.nodes import NodeDirectory
from hangar.agent_registry.preflight import NodePreflight
from hangar.agent_registry.thread_loss_reporter import ThreadLossReporter
from hangar.chat_adapter import api as chat_api
from hangar.chat_adapter.service import ChatService
from hangar.coding_agent_connector.runtime import ConnectorRuntime
from hangar.config import HangarConfig
from hangar.conversation import api as conversation_api
from hangar.shared_memory import api as memory_api
from hangar.task_delivery.connection import FormationConnection


def configure(app):
    commander.configure(app)
    catalog_api.configure(app)
    node_api.configure(app)
    instance_api.configure(app)
    coding_api.configure(app)
    conversation_api.configure(app)
    memory_api.configure(app)
    chat_api.configure(app)
    connector_api.configure(app)


@asynccontextmanager
async def lifespan(app):
    async with catalog_api.lifespan(app):
        app.state.nodes = NodeDirectory(app.state.database, app.state.settings)
        await app.state.nodes.initialize()
        app.state.config = HangarConfig(app.state.config)
        app.state.node_commands = NodeCommands(app.state.nodes, NodePreflight(app.state.settings))
        remover = NodeRemoval(app.state.nodes)
        app.state.node_removal = remover
        tool_environment = os.environ.copy()
        tool_environment.pop(app.state.settings.database.dsn_env, None)
        for account in app.state.settings.chat_accounts:
            tool_environment.pop(account.token_env, None)
        runtime = ConnectorRuntime(env=tool_environment)
        app.state.runtime = runtime
        app.state.instance_commands = InstanceCommands(
            app.state.database, app.state.settings, runtime
        )
        harness = AgentHarness(app.state.database, app.state.settings, runtime)
        app.state.harness = harness
        chat = ChatService(app.state.database, app.state.settings, harness)
        app.state.chat = chat
        formation = FormationConnection(
            app.state.database,
            app.state.settings,
            harness,
            app.state.instance_commands.registry_changed,
        )
        app.state.formation = formation
        deliveries = asyncio.create_task(formation.run())
        turns = asyncio.create_task(harness.run())
        worker = asyncio.create_task(app.state.instance_commands.run())
        observer = NodeObserver(app.state.database, app.state.settings)
        observations = asyncio.create_task(observer.run())
        reporter = ThreadLossReporter(app.state.database, app.state.settings)
        app.state.thread_loss_reporter = reporter
        losses = asyncio.create_task(reporter.run())
        removals = asyncio.create_task(remover.run())
        chats = asyncio.create_task(chat.run())
        app.state.supervisors.extend(
            [worker, observations, turns, deliveries, losses, removals, chats]
        )
        try:
            yield
        finally:
            worker.cancel()
            observations.cancel()
            turns.cancel()
            deliveries.cancel()
            losses.cancel()
            removals.cancel()
            chats.cancel()
            await asyncio.gather(
                worker,
                observations,
                turns,
                deliveries,
                losses,
                removals,
                chats,
                return_exceptions=True,
            )
            await chat.close()
            await remover.close()
            await formation.close()
            try:
                await observer.stop()
            finally:
                try:
                    await harness.close()
                finally:
                    await runtime.close()


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service("hangar", settings, config_path, configure, lifespan)


def main() -> None:
    run("hangar", create_app)
