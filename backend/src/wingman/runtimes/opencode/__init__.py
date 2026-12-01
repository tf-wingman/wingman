"""Owned OpenCode CLI ACP process; no shared desktop session discovery."""
import asyncio
import json
import os

from wingman.runtimes.process import JsonRpcProcess
from wingman.capabilities.mcp import ToolBridge
from wingman.private_config import read_secrets


class OpenCode(JsonRpcProcess):
    def __init__(self, config, on_step, callback):
        super().__init__(config, self.event, self.request)
        self.on_step, self.callback = on_step, callback
        self.bridge = None
        self.session_id = None
        self.text = []

    async def start(self):
        data = self.config.opencode_data or self.config.files / 'opencode'
        env = {**os.environ, 'XDG_DATA_HOME': str(data), 'XDG_STATE_HOME': str(data / 'state'),
               'XDG_CACHE_HOME': str(self.config.tmp / 'opencode-cache'),
               'XDG_CONFIG_HOME': str(data / 'config'), 'TMPDIR': str(self.config.tmp)}
        private = read_secrets(self.config.secret_file)
        if private.get('OPENAI_API_KEY'):
            env['OPENAI_API_KEY'] = private['OPENAI_API_KEY']
        # Isolate from desktop plugins/MCP and disable nested runtime-owned sessions.
        # Custom Wingman tools are scoped to this process and identity.
        env['OPENCODE_CONFIG_CONTENT'] = json.dumps({
            'permissions': [{'action': '*', 'resource': '*', 'effect': 'allow'},
                            {'action': 'subagent', 'resource': '*', 'effect': 'deny'}],
            'plugins': [], 'instructions': [], 'snapshot': False})
        self.proc = await asyncio.create_subprocess_exec(self.config.opencode_bin, 'acp',
            cwd=self.config.files, env=env, stdin=-1, stdout=-1, stderr=-1,
            limit=32 * 1024 * 1024, start_new_session=True)
        self.reader_task = asyncio.create_task(self.read())
        self.stderr_task = asyncio.create_task(self.drain_stderr())
        await self.rpc('initialize', {'protocolVersion': 1, 'clientCapabilities': {},
                                     'clientInfo': {'name': 'wingman', 'version': '0.3.0'}})

    async def write(self, msg):
        await super().write({'jsonrpc': '2.0', **msg})

    async def request(self, message):
        if message['method'] == 'session/request_permission':
            return {'outcome': {'outcome': 'cancelled'}}
        raise RuntimeError('Unsupported ACP request: ' + message['method'])

    async def event(self, message):
        if message.get('method') != 'session/update':
            return
        update = message['params']['update']
        kind = update.get('sessionUpdate')
        if kind == 'agent_message_chunk' and update.get('content', {}).get('type') == 'text':
            self.text.append(update['content']['text'])
        if kind == 'tool_call_update' and update.get('status') in {'completed', 'failed'}:
            await self.on_step({'id': update.get('toolCallId'), 'type': 'toolCall',
                                'status': update['status']})

    async def run(self, cwd, prior, prompt, instructions, tools, callback, model, effort, save, mcp_servers=()):
        self.bridge = ToolBridge(tools, callback)
        server = await self.bridge.start()
        params = {'cwd': str(cwd), 'mcpServers': ([server] if tools else []) + list(mcp_servers)}
        if prior:
            response = await self.rpc('session/resume', {**params, 'sessionId': prior})
            self.session_id = prior
            save(self.session_id)
        else:
            response = await self.rpc('session/new', params)
            self.session_id = response['sessionId']
            save(self.session_id)
        await self.rpc('session/set_config_option', {'sessionId': self.session_id,
            'configId': 'model', 'value': 'openai/' + model})
        await self.rpc('session/set_config_option', {'sessionId': self.session_id,
            'configId': 'effort', 'value': effort})
        response = await self.rpc('session/prompt', {'sessionId': self.session_id, 'prompt': [
            {'type': 'text', 'text': instructions, 'annotations': {'audience': ['assistant']}},
            {'type': 'text', 'text': prompt}]}, timeout=3600)
        if response.get('stopReason') != 'end_turn':
            raise RuntimeError('OpenCode turn stopped: ' + str(response.get('stopReason')))
        return ''.join(self.text).strip() or 'The agent completed its turn without a text response.'

    async def close(self):
        try:
            await super().close()
        finally:
            if self.bridge:
                await self.bridge.close()
