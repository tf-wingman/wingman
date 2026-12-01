"""Capability bundles select tools, skill documents and HTTP MCP servers."""
from pathlib import Path

from pydantic import Field, model_validator

from wingman.definitions import Definition, Name, load_catalog, read_document


class MCPServer(Definition):
    url: str
    headers_env: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def http(self):
        from urllib.parse import urlsplit
        url = urlsplit(self.url)
        if url.scheme not in {'http', 'https'} or not url.hostname or url.username or url.password:
            raise ValueError('MCP requires an HTTP URL without embedded credentials')
        return self


class Bundle(Definition):
    tools: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    mcp: list[str] = Field(default_factory=list)


class Catalog(Definition):
    bundles: dict[Name, Bundle]
    skills: dict[Name, str] = Field(default_factory=dict)
    mcp: dict[Name, MCPServer] = Field(default_factory=dict)

    @classmethod
    def load(cls, directory=None):
        value, base = load_catalog(cls, directory, 'capabilities.json', Path(__file__).with_name('defaults.json'))
        from wingman.capabilities.tools import TOOLS, WORKER_TOOLS, MEMORY_TOOL, CONFIGURE_TOOL
        available = {t['name'] for t in [*TOOLS, *WORKER_TOOLS, MEMORY_TOOL, CONFIGURE_TOOL]}
        for bundle in value.bundles.values():
            if not set(bundle.tools) <= available or not set(bundle.skills) <= value.skills.keys() or not set(bundle.mcp) <= value.mcp.keys():
                raise ValueError('Capability bundle contains an unknown reference')
        for path in value.skills.values():
            read_document(base, path)
        return value, base
