"""Instance settings; all machine-specific values stay in local configuration."""
import json
import os
from pathlib import Path
import socket
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

SOURCE = Path(__file__).resolve().parents[1]


class NodeConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', validate_assignment=True)
    node_id: str = Field(default_factory=socket.gethostname, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}$')
    host_name: str = Field(default_factory=socket.gethostname, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}$')
    network_id: str = Field(default='default', min_length=1, max_length=100)
    bind: str = '127.0.0.1'
    port: int = Field(default=57261, ge=1, le=65535)
    advertise_url: str = 'http://127.0.0.1:57261'
    peers: list[str] = Field(default_factory=list, max_length=100)
    task_url: str = 'http://127.0.0.1:57262'
    root: Path = Field(default_factory=lambda: Path.home() / 'workspace/wingman-data/node')
    workspace: Path = Field(default_factory=lambda: Path.home() / 'workspace/wingman-projects')
    excluded_paths: list[str] = Field(default_factory=list)
    codex_bin: str = 'codex'
    model: str | None = None
    capacity: int = Field(default=2, ge=1, le=64)
    heartbeat_seconds: float = Field(default=2, ge=.1, le=60)
    request_timeout: float = Field(default=2, ge=.1, le=30)
    leader_lease_seconds: float = Field(default=8, ge=1, le=300)
    agents: bool = True

    @field_validator('root', 'workspace')
    @classmethod
    def absolute_path(cls, value):
        return value.expanduser().resolve()

    @field_validator('advertise_url', 'task_url')
    @classmethod
    def url(cls, value):
        parts = urlsplit(value)
        if (parts.scheme not in {'http', 'https'} or not parts.hostname
                or parts.username or parts.password or parts.query or parts.fragment
                or parts.path not in {'', '/'}):
            raise ValueError('Use an HTTP origin without credentials or a path')
        _ = parts.port
        return value.rstrip('/')

    @field_validator('peers')
    @classmethod
    def peer_urls(cls, values):
        return sorted(set(cls.url(value) for value in values))

    @classmethod
    def file(cls):
        return Path(os.environ.get('WINGMAN_CONFIG', str(SOURCE / '.local/node.json'))).expanduser()

    @classmethod
    def load(cls):
        path = cls.file()
        values = json.loads(path.read_text()) if path.exists() else {}
        return cls(**values)

    def identity(self, agent):
        return f'{agent}@{self.host_name}'
