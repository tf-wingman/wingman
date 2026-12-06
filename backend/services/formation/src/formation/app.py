"""Independent formation HTTP entry point."""

from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings

from formation.project import api as project_api
from formation.task import api as task_api


def configure(app):
    project_api.configure(app)
    task_api.configure(app)


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service("formation", settings, config_path, configure)


def main() -> None:
    run("formation", create_app)
