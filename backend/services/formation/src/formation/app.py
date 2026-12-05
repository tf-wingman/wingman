"""Independent formation HTTP entry point."""

from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service("formation", settings, config_path)


def main() -> None:
    run("formation", create_app)
