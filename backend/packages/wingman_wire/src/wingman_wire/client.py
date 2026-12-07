"""Service identity checks with HTTPS by default and explicit HTTP opt-in."""

import ssl
from pathlib import Path

import httpx

from wingman_wire import API_MAJOR
from wingman_wire.models import Meta, Service
from wingman_wire.transport import validate_api_url


class ServiceMismatch(ValueError):
    pass


class ServiceClient:
    def __init__(
        self,
        base_url: str,
        service: Service,
        *,
        ca_file: Path | None = None,
        transport=None,
        allow_insecure_http: bool = False,
    ):
        base_url = validate_api_url(base_url, allow_insecure_http=allow_insecure_http)
        self.service = service
        self.http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            verify=ssl.create_default_context(cafile=ca_file),
            transport=transport,
            timeout=30,
        )
        self.meta: Meta | None = None

    async def connect(self) -> Meta:
        response = await self.http.get("meta")
        response.raise_for_status()
        meta = Meta.model_validate(response.json())
        if meta.service != self.service or meta.api_major != API_MAJOR:
            raise ServiceMismatch(
                f"{self.http.base_url} expected {self.service} API {API_MAJOR}, "
                f"reported {meta.service} API {meta.api_major}"
            )
        self.meta = meta
        return meta

    async def __aenter__(self):
        try:
            await self.connect()
        except BaseException:
            await self.http.aclose()
            raise
        return self

    async def __aexit__(self, *errors):
        await self.http.aclose()
