"""Independent hangar HTTP entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings

from hangar.agent_registry import api as catalog_api
from hangar.agent_registry import node_api
from hangar.agent_registry.nodes import NodeDirectory


def configure(app):
    catalog_api.configure(app)
    node_api.configure(app)


@asynccontextmanager
async def lifespan(app):
    async with catalog_api.lifespan(app):
        app.state.nodes = NodeDirectory(app.state.database, app.state.settings)
        await app.state.nodes.initialize()
        yield


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service("hangar", settings, config_path, configure, lifespan)


def main() -> None:
    run("hangar", create_app)
