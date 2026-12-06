"""Independent hangar HTTP entry point."""

from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings

from hangar.agent_registry.api import configure, lifespan


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service("hangar", settings, config_path, configure, lifespan)


def main() -> None:
    run("hangar", create_app)
