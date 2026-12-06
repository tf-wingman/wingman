"""Independent formation HTTP entry point."""

from pathlib import Path

from fastapi import FastAPI
from wingman_wire.http import create_service, run
from wingman_wire.settings import Settings

from formation import commander
from formation.library import api as library_api
from formation.project import api as project_api
from formation.scheduling_dispatch import api as dispatch_api
from formation.task import api as task_api


def configure(app):
    commander.configure(app)
    library_api.configure(app)
    project_api.configure(app)
    task_api.configure(app)
    dispatch_api.configure(app)


def create_app(settings: Settings, config_path: Path) -> FastAPI:
    return create_service(
        "formation", settings, config_path, configure, runtime_lifespan=dispatch_api.lifespan
    )


def main() -> None:
    run("formation", create_app)
