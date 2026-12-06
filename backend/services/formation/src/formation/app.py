"""Independent formation HTTP entry point."""

from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings

from formation.project.api import configure


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service("formation", settings, config_path, configure)


def main() -> None:
    run("formation", create_app)
