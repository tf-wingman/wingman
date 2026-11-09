"""Documented Claude Agent SDK APIs behind Wingman's private JSONL transport.

No CLI control frames are manufactured. Imported without the optional SDK installed.
See DIRECTIVES/RUNBOOKS/CLAUDE-CODE.md for the protocol assumptions and limitations.
"""
import argparse
import asyncio
import contextlib
import fcntl
import importlib
import importlib.metadata
import json
import os
import pwd
from pathlib import Path
import uuid

if __package__:
    from .opencode_worker import emit, serve as serve_transport
    from .remote_launcher import verify_workspace
else:
    from opencode_worker import emit, serve as serve_transport
    from remote_launcher import verify_workspace


NATIVE_TOOLS = ['Read', 'Write', 'Edit']


def scoped_path(path, root):
    """Reject lexical escapes before touching paths; never follow an untrusted symlink."""
    if not path.is_absolute() or '..' in path.parts or not path.is_relative_to(root):
        return False
    relative = path.relative_to(root)
    blocked = {'.git', '.claude', '.mcp.json', '.ssh', '.aws', '.codex', 'hosts.local.json',
               '.credentials.json', 'credentials.json', 'auth.json', '.netrc'}
    current = root
    for part in relative.parts:
        if part in blocked or part.startswith(('.secret', '.env')) or part.endswith(('.pem', '.key', '.p12')):
            return False
        current = current / part
        if current.is_symlink():
            return False
    return True


def load_sdk():
    try:
        version = importlib.metadata.version('claude-agent-sdk')
        parts = tuple(int(p) for p in version.split('.'))
        if not (parts >= (0, 2, 158) and parts < (0, 3)):
            raise RuntimeError('Claude adapter requires claude-agent-sdk >=0.2.158,<0.3; installed ' + version)
        return (importlib.import_module('claude_agent_sdk'),
                importlib.import_module('claude_agent_sdk.types'), version)
    except importlib.metadata.PackageNotFoundError:
        raise RuntimeError('Optional claude-agent-sdk is not installed on the assigned host') from None


class Worker:
    def __init__(self, root, binary):
        self.root, self.binary = Path(root), binary
        self.params = None
        self.sid = self.turn = self.client = None
        self.pending, self.tasks = {}, set()
        self.lock = self.manifest = None
        self.interrupted = False
        self.ready = asyncio.Event()
        self.interrupt_settled = asyncio.Event()
        self.interrupt_settled.set()

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    @property
    def tid(self):
        return 'claude:' + self.sid if self.sid else None

    def check_thread(self, p):
        if not self.sid or p.get('threadId') != self.tid:
            raise ValueError('Claude session identity mismatch')

    async def rpc(self, method, p):
        if method == 'initialize':
            return {}
        if method in {'thread/start', 'thread/resume'}:
            if self.params:
                raise ValueError('Claude worker is already bound to an agent')
            owner = pwd.getpwuid(os.geteuid())
            boundary = Path(owner.pw_dir) / 'workspace'
            if not scoped_path(self.root, boundary):
                raise ValueError('Claude root must remain in the assigned account workspace')
            verify_workspace(self.root, owner.pw_name)
            workspace = Path(p['cwd'])
            if not scoped_path(workspace, self.root) or workspace == self.root:
                raise ValueError('Claude workspace must be an unredirected project inside the assigned root')
            verify_workspace(workspace, owner.pw_name)
            workspace.mkdir(parents=True, exist_ok=True)
            if p.get('effort') is not None:
                raise ValueError('Claude effort selection is unsupported')
            self.sdk, self.types, version = load_sdk()
            state = self.root / 'ProjectTracker'
            if state.is_symlink() or state.resolve() != state:
                raise ValueError('Redirected Claude state directory')
            state.mkdir(parents=True, exist_ok=True)
            sid = str(uuid.uuid4()) if method == 'thread/start' else p['threadId'].removeprefix('claude:')
            if str(uuid.UUID(sid)) != sid or (method == 'thread/resume' and p['threadId'] != 'claude:' + sid):
                raise ValueError('Invalid Claude session identity')
            self.lock = os.fdopen(os.open(state / ('claude-' + sid + '.lock'),
                os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'a+')
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.manifest = state / ('claude-' + sid + '.json')
            binding = {k: p.get(k) for k in ('cwd', 'name', 'model', 'effort')}
            if method == 'thread/start':
                with self.manifest.open('x') as file:
                    json.dump({'binding': binding, 'used': False}, file)
                os.chmod(self.manifest, 0o600)
            record = self.record()
            if record['binding'] != binding:
                raise ValueError('Claude session belongs to another agent/workspace/selection')
            self.sid, self.params = sid, p
            self.tools = {t['name']: t for t in p['dynamicTools']}
            emit({'method': 'wingman/claudeReady', 'params': {'sdk_version': version,
                  'threadId': self.tid, 'model': p.get('model'), 'live_verified': False}})
            return {'thread': {'id': self.tid}}
        if method == 'turn/start':
            self.check_thread(p)
            if self.turn:
                raise ValueError('Claude already has an owned turn')
            if any(item.get('type') != 'text' for item in p['input']):
                raise ValueError('Claude adapter supports text input only')
            self.turn = 'claude-turn-' + uuid.uuid4().hex
            self.interrupted = False
            self.ready.clear()
            turn = self.turn
            self.spawn(self.prompt(turn, '\n'.join(item['text'] for item in p['input'])))
            return {'turn': {'id': turn}}
        if method == 'turn/interrupt':
            self.check_thread(p)
            if not self.turn or p.get('turnId') != self.turn:
                raise ValueError('Stale Claude turn interrupt')
            # Interrupt only after query has been submitted. Drain ResultMessage in prompt().
            await asyncio.wait_for(self.ready.wait(), 5)
            if self.turn != p['turnId'] or self.client is None:
                raise RuntimeError('Claude turn already ended; interrupt was not applied')
            self.interrupt_settled.clear()
            try:
                await asyncio.wait_for(self.client.interrupt(), 20)
                self.interrupted = True
            finally:
                self.interrupt_settled.set()
            return {}
        raise ValueError('Unsupported Claude control: ' + method)

    def record(self):
        with os.fdopen(os.open(self.manifest, os.O_RDONLY | os.O_NOFOLLOW)) as file:
            return json.load(file)

    async def gate(self, data, tool_use_id, context):
        """PreToolUse runs before auto-approval; never treat allowed_tools as a sandbox."""
        name = data.get('tool_name')
        if name in {'mcp__wingman__' + n for n in self.tools}:
            return {}
        if name in NATIVE_TOOLS:
            raw = data.get('tool_input', {}).get('file_path', '')
            path = Path(raw)
            if not path.is_absolute():
                path = Path(self.params['cwd']) / path
            # Reject redirection and every path outside this project, including symlinks.
            if (raw and scoped_path(path, Path(self.params['cwd']))
                    and path != Path(self.params['cwd']) and not path.is_dir()):
                return {}
        return {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                'permissionDecision': 'deny', 'permissionDecisionReason': 'Outside Wingman Claude tool scope'}}

    async def deny(self, name, arguments, context):
        return self.sdk.PermissionResultDeny(message='Interactive approvals are unsupported; report through Wingman')

    def bridge_tool(self, spec):
        async def call(arguments):
            if not self.turn:
                return {'content': [{'type': 'text', 'text': 'No active owned turn'}], 'isError': True}
            # SDK custom handlers do not receive the native tool-use ID. A fresh request
            # ID is stable for this dispatch only; no claim of cross-reconnect dedupe.
            rid = 'claude-tool-' + uuid.uuid4().hex
            future = asyncio.get_running_loop().create_future()
            self.pending[rid] = future
            try:
                emit({'id': rid, 'method': 'item/tool/call', 'params': {
                    'threadId': self.tid, 'turnId': self.turn, 'callId': rid,
                    'tool': spec['name'], 'arguments': arguments}})
                response = await future
                if 'error' in response:
                    raise RuntimeError('Wingman rejected tool dispatch')
                reply = response['result']
                return {'content': [{'type': 'text', 'text': c['text']} for c in reply['contentItems']],
                        'isError': not reply['success']}
            finally:
                self.pending.pop(rid, None)
        return self.sdk.tool(spec['name'], spec['description'], spec['inputSchema'])(call)

    async def prompt(self, turn, text):
        status, error = 'failed', {'message': 'Claude ended without a terminal result; outcome unknown'}
        try:
            sdk = self.sdk
            bridge = sdk.create_sdk_mcp_server('wingman', tools=[self.bridge_tool(t) for t in self.tools.values()])
            record = self.record()
            session = {'resume': self.sid} if record['used'] else {'session_id': self.sid}
            options = sdk.ClaudeAgentOptions(cwd=self.params['cwd'], cli_path=self.binary,
                model=self.params.get('model'), system_prompt=self.params['developerInstructions'] +
                '\nClaude adapter: text and scoped Read/Write/Edit plus Wingman MCP tools only. '
                'Shell, search, web, subagents, native questions and interactive approvals are unavailable. '
                'Report capability blockers; never imply tests or shell commands ran.',
                tools=NATIVE_TOOLS, allowed_tools=NATIVE_TOOLS + ['mcp__wingman__' + n for n in self.tools],
                mcp_servers={'wingman': bridge}, strict_mcp_config=True, setting_sources=[],
                permission_mode='default', can_use_tool=self.deny,
                hooks={'PreToolUse': [sdk.HookMatcher(hooks=[self.gate])]},
                include_partial_messages=True, stderr=lambda line: None, **session)
            # connect/query/receive/disconnect stay in one task for SDK cancel-scope ownership.
            async with sdk.ClaudeSDKClient(options=options) as client:
                self.client = client
                record['used'] = True
                with os.fdopen(os.open(self.manifest, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW), 'w') as file:
                    json.dump(record, file)
                    file.flush()
                    os.fsync(file.fileno())
                async def prompt_stream():
                    yield {'type': 'user', 'message': {'role': 'user', 'content': text}}
                await client.query(prompt_stream())
                self.ready.set()
                async for message in client.receive_response():
                    if isinstance(message, self.types.SystemMessage) and message.subtype == 'init':
                        if message.data.get('session_id') != self.sid:
                            raise RuntimeError('Claude returned a foreign session')
                    elif isinstance(message, self.types.AssistantMessage):
                        emit({'method': 'wingman/claudeSelection', 'params': {'threadId': self.tid,
                              'turnId': turn, 'model': message.model}})
                        if message.error:
                            raise RuntimeError('Claude assistant error: ' + str(message.error))
                        for block in message.content:
                            if isinstance(block, self.types.TextBlock):
                                emit({'method': 'item/completed', 'params': {'threadId': self.tid, 'turnId': turn,
                                      'item': {'type': 'agentMessage', 'text': block.text}}})
                    elif isinstance(message, self.types.StreamEvent):
                        # Metadata-only progress: no arbitrary native tool inputs in event logs.
                        emit({'method': 'wingman/claudeProgress', 'params': {'threadId': self.tid,
                              'turnId': turn, 'type': message.event.get('type')}})
                    elif isinstance(message, self.types.ResultMessage):
                        if message.session_id != self.sid:
                            raise RuntimeError('Claude result session mismatch')
                        await self.interrupt_settled.wait()
                        reason = getattr(message, 'terminal_reason', None)
                        if self.interrupted and reason in {'aborted_streaming', 'aborted_tools'}:
                            status, error = 'interrupted', None
                        elif (not self.interrupted and reason not in {'aborted_streaming', 'aborted_tools'}
                              and message.subtype == 'success' and not message.is_error and not message.permission_denials):
                            status, error = 'completed', None
                        else:
                            error = {'message': 'Claude terminal result: ' + message.subtype,
                                     'terminal_reason': reason, 'permission_denied': bool(message.permission_denials)}
        except Exception as exc:
            # Provider exceptions may contain prompts, commands or auth diagnostics.
            error = {'message': 'Claude SDK failure (' + type(exc).__name__ + '); outcome unknown; inspect before retry'}
        finally:
            self.client = None
            self.turn = None
            self.ready.set()
            emit({'method': 'turn/completed', 'params': {'threadId': self.tid,
                  'turn': {'id': turn, 'status': status, 'error': error}}})

    async def close(self):
        if self.client:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.client.interrupt(), 3)
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        # Cancellation unwinds the SDK context and disconnects its owned CLI process.
        await asyncio.gather(*tasks, return_exceptions=True)
        for future in self.pending.values():
            if not future.done():
                future.cancel()
        if self.lock:
            self.lock.close()


async def serve(root, binary):
    # Credentials come solely from the operator's existing legitimate CLI installation.
    allowed = {'HOME', 'PATH', 'SHELL', 'USER', 'LOGNAME', 'LANG', 'TERM', 'TMPDIR',
               'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME'}
    for key in list(os.environ):
        if key not in allowed and not key.startswith('LC_'):
            del os.environ[key]
    await serve_transport(root, binary, worker_factory=Worker)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--claude', default='claude')
    args = parser.parse_args()
    asyncio.run(serve(Path(args.root), args.claude))
