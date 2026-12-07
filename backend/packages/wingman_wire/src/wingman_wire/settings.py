"""Operator TOML with explicit environment references for secrets."""

import os
import tomllib
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, PrivateAttr, SecretStr, ValidationInfo, model_validator

from wingman_wire.models import Service, WebBases, WireModel
from wingman_wire.transport import validate_api_url


class DatabaseSettings(WireModel):
    dsn_env: str
    pool_min: int = Field(default=1, ge=1, le=32)
    pool_max: int = Field(default=8, ge=1, le=128)

    @model_validator(mode="after")
    def valid_pool(self):
        if self.pool_min > self.pool_max:
            raise ValueError("pool_min exceeds pool_max")
        return self

    def dsn(self) -> SecretStr:
        value = os.environ.get(self.dsn_env)
        if not value:
            raise ValueError(f"Database environment variable {self.dsn_env} is unset")
        return SecretStr(value)


class TLSSettings(WireModel):
    certificate: Path | None = None
    private_key: Path | None = None
    ca_file: Path | None = None

    @model_validator(mode="after")
    def certificate_pair(self):
        if (self.certificate is None) != (self.private_key is None):
            raise ValueError("TLS requires both certificate and private_key")
        return self


class StorageSettings(WireModel):
    backend: Literal["disk", "s3"] = "disk"
    directory: Path | None = None
    bucket: str | None = None
    endpoint: str | None = None
    region: str = "us-east-1"
    access_key_env: str | None = None
    secret_key_env: str | None = None


class ChatAccountSettings(WireModel):
    instance_id: UUID
    platform: Literal["telegram", "discord"]
    external_account_id: str = Field(min_length=1)
    token_env: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")

    def token(self) -> SecretStr:
        value = os.environ.get(self.token_env)
        if not value:
            raise ValueError(f"Chat credential environment variable {self.token_env} is unset")
        return SecretStr(value)


class Settings(WireModel):
    _allow_insecure_http: bool = PrivateAttr(default=False)

    service: Service
    deployment_id: UUID
    deployment_label: str
    database: DatabaseSettings
    host: str = "127.0.0.1"
    port: int = Field(default=57410, ge=1, le=65535)
    api_prefix: str = "/api/v1"
    path_prefix: str = ""
    browser_origins: list[str] = Field(default_factory=list)
    public_web_bases: WebBases = Field(default_factory=WebBases)
    tls: TLSSettings = Field(default_factory=TLSSettings)
    node_id: UUID | None = None
    cluster_id: UUID | None = None
    node_role: Literal["main", "secondary"] | None = None
    ssh_user: str | None = None
    ssh_host: str | None = None
    ssh_port: int = Field(default=22, ge=1, le=65535)
    ssh_identities: dict[str, Path] = Field(default_factory=dict)
    https_base: str | None = None
    formation_url: str | None = None
    file_store_url: str | None = None
    storage: StorageSettings | None = None
    heartbeat_interval: int = Field(default=30, ge=1, le=300)
    dispatch_concurrency: int = Field(default=8, ge=1, le=256)
    preview_byte_cap: int = Field(default=65536, ge=1, le=1048576)
    commander_handles: dict[str, str] = Field(default_factory=dict)
    chat_accounts: list[ChatAccountSettings] = Field(default_factory=list)

    @property
    def allow_insecure_http(self) -> bool:
        return self._allow_insecure_http

    @model_validator(mode="after")
    def validate_scope(self, info: ValidationInfo):
        self._allow_insecure_http = bool((info.context or {}).get("allow_insecure_http", False))
        if self.chat_accounts and self.service != "hangar":
            raise ValueError("Only Hangar configures chat accounts")
        identities = [
            (account.platform, account.external_account_id) for account in self.chat_accounts
        ]
        recipients = [(account.instance_id, account.platform) for account in self.chat_accounts]
        if len(set(identities)) != len(identities) or len(set(recipients)) != len(recipients):
            raise ValueError("Each agent needs its own account on each configured platform")
        for key in ("https_base", "formation_url", "file_store_url"):
            if value := getattr(self, key):
                try:
                    validate_api_url(value, allow_insecure_http=self.allow_insecure_http)
                except ValueError as error:
                    raise ValueError(f"{key}: {error}") from error
        for value in (self.api_prefix, self.path_prefix):
            if value and (not value.startswith("/") or value.endswith("/")):
                raise ValueError("URL prefixes must start with / and have no trailing /")
        if not self.api_prefix:
            raise ValueError("api_prefix is required")
        if self.service == "hangar" and not all(
            (self.node_id, self.cluster_id, self.node_role, self.ssh_user, self.ssh_host)
        ):
            raise ValueError("Hangar requires node, cluster, role and SSH identity")
        return self


def load_settings(
    path: Path, expected_service: Service, *, allow_insecure_http: bool = False
) -> Settings:
    with path.open("rb") as source:
        settings = Settings.model_validate(
            tomllib.load(source), context={"allow_insecure_http": allow_insecure_http}
        )
    if settings.service != expected_service:
        raise ValueError(f"Expected {expected_service} deployment configuration")
    return settings
