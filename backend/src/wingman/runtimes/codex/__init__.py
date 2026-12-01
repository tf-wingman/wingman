"""Codex app-server adapter. Owns all Codex protocol and turn handling."""
import asyncio
import json
import os
import tomllib

from wingman.private_config import read_secrets
from wingman.runtimes.process import JsonRpcProcess


class Codex(JsonRpcProcess):
    def __init__(self, config, on_step, callback):
        super().__init__(config, self.event, self.request)
        self.on_step, self.callback = on_step, callback
        self.done = None
        self.messages = []
        self.tools = []

    async def start(self):
        # Runtime-only overrides keep this organization independent of desktop MCP sessions.
        # Never rewrite the user's Codex configuration or copy credentials.
        args = [self.config.codex_bin, 'app-server', '--listen', 'stdio://']
        path = self.config.codex_home / 'config.toml'
        if path.exists():
            conf = tomllib.loads(path.read_text())
            for name in conf.get('mcp_servers', {}):
                args += ['-c', f'mcp_servers.{name}.enabled=false']
            for name in conf.get('plugins', {}):
                args += ['-c', f'plugins.{name}.enabled=false']
        args += ['-c', 'web_search="live"']
        env = {**os.environ, 'CODEX_HOME': str(self.config.codex_home), 'TMPDIR': str(self.config.tmp)}
        private = read_secrets(self.config.secret_file)
        if private.get('OPENAI_API_KEY'):
            # Use a process-only provider key without copying desktop authentication.
            env['OPENAI_API_KEY'] = private['OPENAI_API_KEY']
            args += ['-c', 'model_provider="wingman-api"',
                     '-c', 'model_providers.wingman-api.name="Wingman API"',
                     '-c', 'model_providers.wingman-api.base_url="https://api.openai.com/v1"',
                     '-c', 'model_providers.wingman-api.wire_api="responses"',
                     '-c', 'model_providers.wingman-api.env_key="OPENAI_API_KEY"']
        cwd = self.config.files
        self.proc = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            limit=32 * 1024 * 1024, start_new_session=True)
        self.reader_task = asyncio.create_task(self.read())
        self.stderr_task = asyncio.create_task(self.drain_stderr())
        await self.rpc('initialize', {'clientInfo': {'name': 'wingman', 'title': 'Wingman', 'version': '0.2.0'},
                                      'capabilities': {'experimentalApi': True}})
        await self.write({'method': 'initialized', 'params': {}})

    async def event(self, message):
        method, params = message.get('method'), message.get('params', {})
        if method == 'item/completed':
            item = params['item']
            if item.get('type') == 'agentMessage':
                self.messages.append(item)
            if self.on_step:
                await self.on_step(item)
        elif method == 'turn/completed' and self.done and not self.done.done():
            self.done.set_result(params['turn'])
        elif method == 'wingman/runtimeExited' and self.done and not self.done.done():
            self.done.set_exception(RuntimeError('Local agent transport exited; inspect work before retry'))

    async def request(self, message):
        params = message.get('params', {})
        if message['method'] == 'item/tool/call':
            try:
                arguments = params['arguments']
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
                if params['tool'] not in {tool['name'] for tool in self.tools}:
                    raise ValueError('Tool is unavailable to this agent')
                value = await self.callback(params['tool'], arguments)
                return {'success': True, 'contentItems': [{'type': 'inputText', 'text': json.dumps(value)}]}
            except Exception as exc:
                return {'success': False, 'contentItems': [{'type': 'inputText', 'text': str(exc)}]}
        if 'requestApproval' in message['method']:
            return {'decision': 'decline'}
        if message['method'] == 'item/tool/requestUserInput':
            return {'answers': {item['id']: {'answers': ['Ask the human in web chat; mark blocked and yield.']}
                                for item in params.get('questions', [])}}
        raise RuntimeError('Unsupported agent request: ' + message['method'])

    async def run(self, cwd, prior, prompt, instructions, tools, callback, model, effort, save,
                  mcp_servers=()):
        self.tools, self.callback = tools, callback
        self.done = asyncio.get_running_loop().create_future()
        params = {'cwd': str(cwd), 'approvalPolicy': 'never', 'sandbox': 'danger-full-access',
                  'developerInstructions': instructions, 'model': model}
        if prior:
            response = await self.rpc('thread/resume', {**params, 'threadId': prior, 'excludeTurns': True})
        else:
            response = await self.rpc('thread/start', {**params, 'dynamicTools': self.tools})
        thread_id = response['thread']['id']
        save(thread_id)
        response = await self.rpc('turn/start', {'threadId': thread_id,
            'effort': effort, 'input': [{'type': 'text', 'text': prompt}]})
        self.turn_id = response['turn']['id']
        turn = await asyncio.wait_for(self.done, timeout=3600)
        if turn['status'] != 'completed':
            raise RuntimeError('Agent turn did not complete: ' + str(turn.get('error') or turn['status']))
        finals = [message['text'] for message in self.messages if message.get('phase') == 'final_answer']
        texts = finals or [message['text'] for message in self.messages]
        return '\n\n'.join(texts).strip() or 'The agent completed its turn without a text response.'
