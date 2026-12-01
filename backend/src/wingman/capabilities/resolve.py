"""Attach only selected capabilities and enforce the same boundary on callbacks."""
import json
import os
import re

import httpx

from wingman.capabilities.tools import TOOLS, WORKER_TOOLS, MEMORY_TOOL, CONFIGURE_TOOL
from wingman.definitions import read_document
from wingman.private_config import read_secrets


class Capabilities:
    def __init__(self, catalog, base, names, callback, secret_file=None):
        self.catalog, self.base, self.names = catalog, base, names
        self.callback = callback
        self.tools, self.skills, self.remote = [], [], {}
        self.clients = []
        self.secrets = {**os.environ, **read_secrets(secret_file)}

    async def __aenter__(self):
        builtins = {t['name']: t for t in [*TOOLS, *WORKER_TOOLS, MEMORY_TOOL, CONFIGURE_TOOL]}
        tool_names, skill_names, server_names = set(), set(), set()
        for name in self.names:
            bundle = self.catalog.bundles[name]
            tool_names.update(bundle.tools)
            skill_names.update(bundle.skills)
            server_names.update(bundle.mcp)
        self.tools = [builtins[name] for name in sorted(tool_names)]
        self.skills = []
        for name in sorted(skill_names):
            content, path = read_document(self.base, self.catalog.skills[name])
            self.skills.append(f'Skill: {name}\nSupporting files: {path.parent}\n{content}')
        try:
            for name in sorted(server_names):
                spec = self.catalog.mcp[name]
                headers = {'Accept': 'application/json, text/event-stream'}
                for header, secret in spec.headers_env.items():
                    if secret not in self.secrets:
                        raise ValueError(f'Missing MCP credential: {secret}')
                    headers[header] = self.secrets[secret]
                client = httpx.AsyncClient(headers=headers, timeout=30, trust_env=False)
                self.clients.append((client, spec.url))
                initialized = await self.rpc(client, spec.url, 'initialize', {
                    'protocolVersion': '2025-03-26', 'capabilities': {},
                    'clientInfo': {'name': 'wingman', 'version': '1'}})
                client.headers['MCP-Protocol-Version'] = initialized['protocolVersion']
                notification = await client.post(spec.url, json={'jsonrpc': '2.0', 'method': 'notifications/initialized'})
                notification.raise_for_status()
                result = await self.rpc(client, spec.url, 'tools/list', {})
                if result.get('nextCursor'):
                    raise ValueError('Paginated MCP tool lists are not supported')
                for item in result['tools']:
                    alias = re.sub(r'[^a-zA-Z0-9_-]', '_', f'mcp_{name}_{item["name"]}')
                    if alias in self.remote or alias in tool_names or len(alias) > 64:
                        raise ValueError('MCP tool alias is duplicated or too long')
                    self.remote[alias] = (client, spec.url, item['name'])
                    self.tools.append({'type': 'function', 'name': alias,
                        'description': item.get('description', ''), 'inputSchema': item['inputSchema']})
            return self
        except BaseException:
            await self.__aexit__(None, None, None)
            raise

    async def rpc(self, client, url, method, params):
        import uuid
        identifier = uuid.uuid4().hex
        response = await client.post(url, json={'jsonrpc': '2.0', 'id': identifier, 'method': method, 'params': params})
        response.raise_for_status()
        if response.headers.get('mcp-session-id'):
            client.headers['Mcp-Session-Id'] = response.headers['mcp-session-id']
        if response.headers.get('content-type', '').startswith('text/event-stream'):
            messages = [json.loads('\n'.join(line[5:].lstrip() for line in event.splitlines()
                        if line.startswith('data:'))) for event in response.text.replace('\r\n', '\n').split('\n\n')
                        if any(line.startswith('data:') for line in event.splitlines())]
            value = next((item for item in messages if item.get('id') == identifier), None)
        else:
            value = response.json()
        if not value or value.get('id') != identifier or 'error' in value:
            raise ValueError(f'MCP {method} failed')
        return value['result']

    async def call(self, name, arguments):
        if name not in {t['name'] for t in self.tools}:
            raise ValueError('Tool is unavailable to this agent')
        if name in self.remote:
            client, url, remote = self.remote[name]
            return await self.rpc(client, url, 'tools/call', {'name': remote, 'arguments': arguments})
        return await self.callback(name, arguments)

    async def __aexit__(self, *_):
        for client, url in self.clients:
            try:
                if 'Mcp-Session-Id' in client.headers:
                    await client.delete(url, timeout=2)
            except httpx.HTTPError:
                pass
            finally:
                await client.aclose()
        self.clients.clear()
