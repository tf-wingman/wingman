"""Required node configuration and a shared federation membership file."""
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, field_validator, model_validator
from wingman.interfaces import InterfaceConfig

ID = r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}$'


def origin(value):
    parts = urlsplit(value)
    if (parts.scheme not in {'http', 'https'} or not parts.hostname
            or parts.username or parts.password or parts.query or parts.fragment
            or parts.path not in {'', '/'}):
        raise ValueError('Use an HTTP origin without credentials or a path')
    _ = parts.port
    return value.rstrip('/')


class NetworkNode(BaseModel):
    model_config = ConfigDict(extra='forbid')
    node_id: str = Field(pattern=ID)
    host_name: str = Field(pattern=ID)
    url: str
    enabled: bool = True
    fallback_url: str | None = None

    @field_validator('url', 'fallback_url')
    @classmethod
    def validate_url(cls, value):
        return origin(value) if value is not None else None

    @property
    def endpoints(self):
        return (self.url,) if self.fallback_url is None else (self.url, self.fallback_url)


class NetworkConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    network_id: str = Field(min_length=1, max_length=100)
    task_url: str
    nodes: list[NetworkNode] = Field(min_length=1, max_length=101)
    master_node_id: str | None = None
    discord_bot_ids: list[str] = Field(default_factory=list, max_length=101)
    _task_url = field_validator('task_url')(origin)

    @field_validator('discord_bot_ids')
    @classmethod
    def discord_ids(cls, value):
        if (any(not v.isascii() or not v.isdigit() or int(v) <= 0 for v in value)
                or len(value) != len(set(value))):
            raise ValueError('Discord bot IDs must be unique positive numeric IDs')
        return value

    @model_validator(mode='after')
    def unique_nodes(self):
        if self.master_node_id and self.master_node_id not in {node.node_id for node in self.nodes}:
            raise ValueError('Master must be a configured node')
        for field in ['node_id', 'host_name']:
            values = [getattr(node, field) for node in self.nodes]
            if len(values) != len(set(values)):
                raise ValueError(f'Duplicate network {field}')
        endpoints = [url for node in self.nodes for url in node.endpoints]
        if len(endpoints) != len(set(endpoints)):
            raise ValueError('Duplicate network URL')
        return self


class NodeConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)
    node_id: str = Field(pattern=ID)
    bind: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    network_file: Path
    database: Path
    frontend: Path
    lock_file: Path
    files: Path
    tmp: Path
    logs: Path
    workspace: Path
    coordinator_workspace: Path
    runtime_dir: Path
    memory_database: Path
    library: Path | None = None
    secret_file: Path | None = None
    interfaces: list[InterfaceConfig] = Field(default_factory=list)
    excluded_paths: list[str] = Field(default_factory=list)
    capacity: int = Field(default=2, ge=1, le=64)
    heartbeat_seconds: float = Field(default=2, ge=.1, le=60)
    request_timeout: float = Field(default=2, ge=.1, le=30)
    leader_lease_seconds: float = Field(default=8, ge=1, le=300)
    agents: bool = True
    _components: object = PrivateAttr(default=None)
    _network: NetworkConfig = PrivateAttr()
    _config_path: Path | None = PrivateAttr(default=None)

    @field_validator('frontend', 'network_file', 'database', 'lock_file', 'files', 'tmp', 'logs',
                     'workspace', 'coordinator_workspace', 'runtime_dir', 'memory_database', 'library', 'secret_file', mode='before')
    @classmethod
    def path(cls, value, info: ValidationInfo):
        if value is None and info.field_name in {'library', 'secret_file'}:
            return None
        if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
            raise ValueError('Path must not be empty')
        path = Path(value).expanduser()
        if not path.is_absolute():
            base = (info.context or {}).get('base_dir')
            if base is None:
                raise ValueError('Relative paths require a configuration file')
            path = base / path
        return path.resolve()

    @model_validator(mode='after')
    def validate_layout_and_network(self):
        if len({item.name for item in self.interfaces}) != len(self.interfaces):
            raise ValueError('Interface names must be unique')
        if self.interfaces and (self.secret_file is None or not self.secret_file.is_file()):
            raise ValueError('Interfaces require a private secret_file')
        if not (self.frontend / 'index.html').is_file():
            raise ValueError('frontend must contain built index.html; build the frontend before startup')
        for field in ['database', 'lock_file', 'files', 'tmp', 'logs', 'coordinator_workspace', 'runtime_dir', 'memory_database', 'network_file']:
            path = getattr(self, field)
            if path == self.workspace or self.workspace in path.parents or path in self.workspace.parents:
                raise ValueError(f'{field} must be separate from the project workspace')
        for field in ['files', 'tmp', 'logs', 'workspace', 'coordinator_workspace', 'runtime_dir']:
            path = getattr(self, field)
            if path.exists() and not path.is_dir():
                raise ValueError(f'{field} must be a directory')
        for field in ['database', 'memory_database', 'lock_file']:
            path = getattr(self, field)
            if path.exists() and not path.is_file():
                raise ValueError(f'{field} must be a file')
        if len({self.database, self.memory_database, self.lock_file}) != 3:
            raise ValueError('Database, memory database and lock file must differ')
        for field in ['files', 'tmp', 'logs']:
            path = getattr(self, field)
            if any(path == database or path in database.parents for database in [self.database, self.memory_database]):
                raise ValueError('Databases must be outside managed files, temporary storage and logs')
        try:
            self._network = NetworkConfig.model_validate_json(self.network_file.read_text())
        except (OSError, ValueError) as exc:
            raise ValueError(f'Cannot load network configuration: {exc}') from exc
        if self.node_id not in {node.node_id for node in self._network.nodes}:
            raise ValueError('Node is absent from the network configuration')
        if not self.local_node.enabled:
            raise ValueError('This node is disabled in the network configuration')
        for url in self.local_node.endpoints:
            parts = urlsplit(url)
            advertised_port = parts.port if parts.port is not None else (443 if parts.scheme == 'https' else 80)
            if advertised_port != self.port:
                raise ValueError('Listen port must match this node\'s configured network URL')
        for interface in self.interfaces:
            self.components.agents.require(interface.agent)
        self.components
        return self

    @property
    def components(self):
        if self._components is None:
            from wingman.application.composition import Library
            self._components = Library.load(self.library)
        return self._components

    @property
    def network_id(self):
        return self._network.network_id

    @property
    def local_node(self):
        return next(node for node in self._network.nodes if node.node_id == self.node_id)

    @property
    def host_name(self):
        return self.local_node.host_name

    @property
    def advertise_url(self):
        return self.local_node.url

    @property
    def peer_nodes(self):
        return [node for node in self._network.nodes if node.node_id != self.node_id and node.enabled]

    @property
    def peers(self):
        return [node.url for node in self.peer_nodes]

    @property
    def master_node_id(self):
        return self._network.master_node_id

    @property
    def task_url(self):
        return self._network.task_url

    @property
    def discord_bot_ids(self):
        return self._network.discord_bot_ids

    url = staticmethod(origin)

    @classmethod
    def load(cls, filename=None):
        filename = filename or os.environ.get('WINGMAN_CONFIG')
        if not filename:
            raise ValueError('Configuration required: --config FILE or WINGMAN_CONFIG')
        path = Path(filename).expanduser().resolve()
        try:
            values = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            raise ValueError(f'Cannot read node configuration: {path}: {exc}') from exc
        config = cls.model_validate(values, context={'base_dir': path.parent})
        config._config_path = path
        return config

    def save(self):
        if self._config_path is None:
            raise ValueError('Configuration was not loaded from a file')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=self._config_path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(self.model_dump_json(indent=2) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._config_path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)

    def identity(self, agent):
        return f'{agent}@{self.host_name}'
