"""Independent file_store HTTP entry point."""

from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings

from file_store.file_storage.api import configure, lifespan


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service("file_store", settings, config_path, configure, runtime_lifespan=lifespan)


def main() -> None:
    run("file_store", create_app)
