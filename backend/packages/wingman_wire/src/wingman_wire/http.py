"""Independent service lifecycle, metadata and operator configuration routes."""

import argparse
import os
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

import psycopg
import uvicorn
from fastapi import FastAPI, Header, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from wingman_wire import API_MAJOR
from wingman_wire.config import ConfigManager, view_etag
from wingman_wire.database import Database, fingerprint
from wingman_wire.diagnostics import OperationLog, configure_logging
from wingman_wire.errors import ApiError, install_errors
from wingman_wire.models import (
    ConfigPatch,
    ConfigPending,
    ConfigResult,
    ConfigView,
    ErrorBody,
    Meta,
    Service,
)
from wingman_wire.protocol import FRAME_ADAPTER
from wingman_wire.settings import Settings, load_settings


def representation(request: Request, body, *, etag=None, status=200):
    if isinstance(body, BaseModel):
        body = body.model_dump(mode="json")
    value = jsonable_encoder(body)
    tag = etag or f'"{fingerprint(value)}"'
    candidates = request.headers.get("if-none-match", "").split(",")
    if request.method in ("GET", "HEAD") and any(
        candidate.strip() in (tag, f"W/{tag}", "*") for candidate in candidates
    ):
        return Response(status_code=304, headers={"ETag": tag})
    return JSONResponse(value, status_code=status, headers={"ETag": tag})


def create_service(
    service: Service,
    settings: Settings,
    config_path: Path,
    configure: Callable[[FastAPI], None] | None = None,
    runtime_lifespan=None,
) -> FastAPI:
    if settings.service != service:
        raise ValueError("Service does not match deployment configuration")

    @asynccontextmanager
    async def lifespan(app):
        database = Database(settings)
        app.state.database = database
        await database.open()
        try:
            config = ConfigManager(database, settings, config_path)
            app.state.config = config
            await config.initialize()
            async with AsyncExitStack() as stack:
                if runtime_lifespan:
                    await stack.enter_async_context(runtime_lifespan(app))
                app.state.ready = True
                yield
        finally:
            app.state.ready = False
            await database.pool.close()

    errors = {code: {"model": ErrorBody} for code in (404, 409, 410, 412, 422, 503)}
    app = FastAPI(
        title=f"Wingman {service}",
        version="0.1.0",
        lifespan=lifespan,
        openapi_url=f"{settings.api_prefix}/openapi.json",
        docs_url=f"{settings.api_prefix}/docs",
        redoc_url=None,
        responses=errors,
    )
    app.state.settings = settings
    app.state.config_path = config_path
    app.state.ready = False
    app.state.supervisors = []
    app.state.capabilities = ["config"]
    install_errors(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.browser_origins,
        allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key", "If-Match", "If-None-Match"],
        expose_headers=[
            "ETag",
            "Location",
            "Content-Disposition",
            "Content-Length",
            "X-Content-Hash",
            "X-Hash-Algorithm",
        ],
    )
    app.add_middleware(OperationLog, service=service)

    @app.exception_handler(psycopg.Error)
    async def database_error(request: Request, error: psycopg.Error):
        # PostgreSQL exception strings may include rejected SQL values.
        body = ErrorBody(
            code="database_unavailable", message="Database operation failed", retryable=True
        )
        return JSONResponse(body.model_dump(mode="json"), status_code=503)

    @app.get("/health/live")
    async def live():
        return {"status": "alive", "service": service}

    @app.get("/health/ready")
    async def ready():
        if not app.state.ready:
            raise ApiError(503, "not_ready", "Service startup is incomplete", retryable=True)
        if any(task.done() for task in app.state.supervisors):
            raise ApiError(
                503, "worker_failed", "A supervised service worker stopped", retryable=True
            )
        try:
            await app.state.database.check_revision()
        except (RuntimeError, psycopg.Error) as error:
            raise ApiError(
                503, "not_ready", "Database schema is unavailable or incompatible", retryable=True
            ) from error
        return {"status": "ready", "service": service}

    @app.get(f"{settings.api_prefix}/meta", response_model=Meta)
    async def meta(request: Request):
        body = Meta(
            service=service,
            deployment={"id": settings.deployment_id, "label": settings.deployment_label},
            api_major=API_MAJOR,
            server_time=datetime.now(UTC),
            capabilities=list(app.state.capabilities),
            public_web_bases=settings.public_web_bases,
            node={"id": settings.node_id, "label": f"{settings.ssh_user}@{settings.ssh_host}"}
            if settings.node_id
            else None,
            cluster={"id": settings.cluster_id, "label": settings.deployment_label}
            if settings.cluster_id
            else None,
        )
        return representation(request, body)

    if service in ("formation", "hangar"):

        @app.get(f"{settings.api_prefix}/protocol/schema")
        async def protocol_schema(request: Request):
            return representation(request, FRAME_ADAPTER.json_schema())

    def validate_config_node(node_id):
        if service != "hangar":
            if node_id is not None:
                raise ApiError(422, "unexpected_node", "This service uses deployment-scoped Config")
        elif node_id is None:
            raise ApiError(422, "node_required", "Hangar Config requires node_id")

    @app.get(f"{settings.api_prefix}/config", response_model=ConfigView)
    async def get_config(request: Request, node_id: Annotated[UUID | None, Query()] = None):
        validate_config_node(node_id)
        body = await app.state.config.read(**({"node_id": node_id} if service == "hangar" else {}))
        return representation(request, body, etag=view_etag(body))

    @app.patch(
        f"{settings.api_prefix}/config",
        response_model=ConfigResult,
        responses={
            202: {"model": ConfigPending, "description": "Setting change awaiting application"}
        },
    )
    async def patch_config(
        request: Request,
        patch: ConfigPatch,
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
        if_match: Annotated[str, Header()],
    ):
        status, body = await app.state.config.patch(patch, idempotency_key, if_match)
        return representation(request, body, status=status, etag=f'"{body["revision"]}"')

    if configure:
        configure(app)
    if not settings.path_prefix:
        return app
    root = FastAPI(
        openapi_url=None, docs_url=None, redoc_url=None, lifespan=lambda _: lifespan(app)
    )
    root.mount(settings.path_prefix, app)
    root.state.service_app = app
    return root


def run(service: Service, factory: Callable) -> None:
    parser = argparse.ArgumentParser(description=f"Run the Wingman {service} service")
    parser.add_argument(
        "--config", type=Path, default=os.environ.get(f"WINGMAN_{service.upper()}_CONFIG")
    )
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="Allow plaintext HTTP listeners and service connections (HTTPS remains verified)",
    )
    args = parser.parse_args()
    if args.config is None:
        parser.error("Supply --config or the service-specific configuration environment variable")
    settings = load_settings(args.config, service, allow_insecure_http=args.allow_insecure_http)
    if not settings.tls.certificate and not args.allow_insecure_http:
        parser.error("Configure TLS certificate/key or explicitly pass --allow-insecure-http")
    configure_logging()
    uvicorn.run(
        factory(settings, args.config),
        host=settings.host,
        port=settings.port,
        ssl_certfile=str(settings.tls.certificate) if settings.tls.certificate else None,
        ssl_keyfile=str(settings.tls.private_key) if settings.tls.private_key else None,
        access_log=False,
    )
