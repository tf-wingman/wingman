"""Standard-library OpenCode v1 HTTP/MCP bridge, owned over SSH stdio.

One worker/server per named Wingman agent. No user config writes or auth reads.
The controller is authoritative for sessions, jobs, tools and authorization.
"""
import argparse
import asyncio
import base64
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sys
import tempfile
import urllib.error
import urllib.request
import uuid


def emit(value):
    print(json.dumps(value), flush=True)


def catalog(data):
    """Return only nonsecret identifiers/variants for connected providers."""
    connected = set(data.get('connected', []))
    return {p['id'] + '/' + mid: model for p in data.get('all', []) if p['id'] in connected
            for mid, model in p.get('models', {}).items()}


def select_model(data, model, effort):
    models = catalog(data)
    if model not in models:
        raise ValueError('Exact OpenCode provider/model unavailable: ' + str(model))
    variants = models[model].get('variants', {})
    if not effort or effort not in variants:
        raise ValueError('Exact OpenCode variant unavailable: ' + str(effort))
    provider, mid = model.split('/', 1)
    return {'providerID': provider, 'modelID': mid}


class Worker:
    def __init__(self, root, binary):
        self.root, self.binary = Path(root), binary
        self.proc = None
        self.base = None
        self.tid = None
        self.turn = None
        self.pending = {}
        self.tasks = set()
        self.params = {}
        self.tools = {}
        self.token = secrets.token_hex(24)
        self.auth = base64.b64encode(('opencode:' + secrets.token_hex(32)).encode()).decode()
        self.bridge = None
        self.temp = None
        self.interrupted = False
        self.interrupt_settled = asyncio.Event()
        self.interrupt_settled.set()
        self.lock = None
        self.stream = None
        self.mcp_instance = uuid.uuid4().hex

    async def http(self, method, path, body=None, timeout=60):
        def send():
            req = urllib.request.Request(self.base + path, method=method,
                headers={'Authorization': 'Basic ' + self.auth, 'Content-Type': 'application/json'},
                data=json.dumps(body).encode() if body is not None else None)
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(req, timeout=timeout) as response:
                    raw = response.read(32 * 1024 * 1024)
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as exc:
                # Never put third-party response bodies (possibly prompts/secrets) on the wire.
                raise RuntimeError(f'OpenCode {method} {path.split("?")[0]}: HTTP {exc.code}') from None
        return await asyncio.to_thread(send)

    async def start_server(self, params):
        workspace = Path(params['cwd'])
        # No symlink redirection, traversal, or execution outside the assigned root.
        if workspace.resolve() != workspace or not workspace.is_relative_to(self.root):
            raise ValueError('OpenCode workspace redirects or escapes assigned root')
        workspace.mkdir(parents=True, exist_ok=True)
        state = self.root / 'ProjectTracker'
        state.mkdir(parents=True, exist_ok=True)
        name = hashlib.sha256(params['name'].encode()).hexdigest()
        self.lock = os.fdopen(os.open(state / ('opencode-' + name + '.lock'),
                                     os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'a+')
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.temp = tempfile.TemporaryDirectory(prefix='.wingman-opencode-', dir=self.root)
        os.chmod(self.temp.name, 0o700)
        socket = str(Path(self.temp.name) / 'mcp.sock')
        self.bridge = await asyncio.start_unix_server(self.tool_request, path=socket, limit=1024 * 1024)
        self.tools = {t['name']: t for t in params['dynamicTools']}
        # Existing app login is the credential source. Do not lend this runtime
        # provider/audio/Telegram keys from the coordinator's environment.
        allowed = {'HOME', 'PATH', 'SHELL', 'USER', 'LOGNAME', 'LANG', 'TERM',
                   'TMPDIR', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME'}
        env = {key: value for key, value in os.environ.items() if key in allowed or key.startswith('LC_')}
        env['OPENCODE_SERVER_USERNAME'] = 'opencode'
        env['OPENCODE_SERVER_PASSWORD'] = base64.b64decode(self.auth).decode().split(':', 1)[1]
        env['OPENCODE_CONFIG_CONTENT'] = json.dumps({
            'autoupdate': False, 'share': 'disabled',
            'permission': {'*': 'deny', 'read': 'allow', 'edit': 'allow', 'bash': 'allow',
                           'glob': 'allow', 'grep': 'allow', 'list': 'allow', 'wingman_*': 'allow',
                           'external_directory': 'deny', 'task': 'deny'},
            'mcp': {'wingman': {'type': 'local', 'enabled': True,
                'command': [sys.executable, str(Path(__file__).resolve()), '--mcp', socket, '--token', self.token, '--instance', self.mcp_instance]}}})
        self.proc = await asyncio.create_subprocess_exec(self.binary, 'serve', '--hostname', '127.0.0.1',
            '--port', '0', cwd=workspace, env=env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        async with asyncio.timeout(30):
            while line := await self.proc.stdout.readline():
                found = re.search(rb'http://127\.0\.0\.1:(\d+)', line)
                if found:
                    self.base = 'http://127.0.0.1:' + found[1].decode()
                    break
            else:
                raise RuntimeError('OpenCode server exited before ready')
        self.spawn(self.drain())
        health = await self.http('GET', '/global/health')
        version = health.get('version', '')
        if not version.startswith('1.'):
            raise RuntimeError('Unsupported OpenCode server version: ' + version + '; v1 adapter required')
        emit({'method': 'wingman/opencodeReady', 'params': {'version': version, 'pid': self.proc.pid}})
        # Refuse silent missing organization tools before submitting any prompt.
        status = await self.http('GET', '/mcp')
        if status.get('wingman', {}).get('status') != 'connected':
            raise RuntimeError('OpenCode Wingman MCP bridge did not connect')

    async def drain(self):
        while await self.proc.stdout.readline():
            pass

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def tool_request(self, reader, writer):
        try:
            request = json.loads(await reader.readline())
            if not secrets.compare_digest(request.pop('token', ''), self.token):
                raise ValueError('Invalid bridge identity')
            if request['method'] == 'tools/list':
                result = {'tools': [{k: v for k, v in tool.items() if k != 'type'} for tool in self.tools.values()]}
            elif request['method'] == 'tools/call':
                p = request['params']
                if not self.tid or not self.turn or p['name'] not in self.tools:
                    raise ValueError('Tool call has no active owned turn or is not exposed')
                rid = 'oc-tool-' + request['call_id']
                future = asyncio.get_running_loop().create_future()
                if rid in self.pending:
                    raise ValueError('Concurrent duplicate tool request')
                self.pending[rid] = future
                try:
                    emit({'id': rid, 'method': 'item/tool/call', 'params': {
                        'threadId': 'opencode:' + self.tid, 'turnId': self.turn,
                        'callId': request['call_id'], 'tool': p['name'], 'arguments': p.get('arguments', {})}})
                    response = await future
                    if 'error' in response:
                        raise RuntimeError('Wingman tool dispatcher rejected request')
                    reply = response['result']
                    result = {'content': [{'type': 'text', 'text': c['text']} for c in reply['contentItems']],
                              'isError': not reply['success']}
                finally:
                    self.pending.pop(rid, None)
            else:
                raise ValueError('Unsupported bridge method')
            writer.write((json.dumps({'result': result}) + '\n').encode())
        except Exception as exc:
            writer.write((json.dumps({'error': str(exc)}) + '\n').encode())
        finally:
            await writer.drain()
            writer.close()
            await writer.wait_closed()

    async def rpc(self, method, p):
        if method == 'initialize':
            return {}
        if method == 'engine/models':
            await self.start_server(p)
            data = catalog(await self.http('GET', '/provider'))
            return {'engine': 'opencode', 'models': [{'model': mid, 'variants': sorted(m.get('variants', {}))}
                                                    for mid, m in sorted(data.items())]}
        if method in {'thread/start', 'thread/resume'}:
            if self.proc:
                raise ValueError('OpenCode worker is already bound to an agent session')
            self.params = p
            await self.start_server(p)
            select_model(await self.http('GET', '/provider'), p['model'], p['effort'])
            if method == 'thread/resume':
                tid = p['threadId'].removeprefix('opencode:')
                if not re.fullmatch(r'ses_[a-zA-Z0-9]+', tid):
                    raise ValueError('Invalid OpenCode session identity')
                session = await self.http('GET', '/session/' + tid)
                if session.get('directory') != p['cwd']:
                    raise ValueError('OpenCode resumed session belongs to another workspace')
                # An acknowledged abort is required before replaying any interrupted inbox.
                if await self.http('POST', '/session/' + tid + '/abort') is not True:
                    raise RuntimeError('OpenCode resume abort not acknowledged')
            else:
                session = await self.http('POST', '/session', {'title': p['name']})
            self.tid = session['id']
            self.spawn(self.events())
            return {'thread': {'id': 'opencode:' + self.tid}}
        if method == 'turn/start':
            self.check_thread(p)
            if self.turn:
                raise ValueError('OpenCode session already has an owned turn')
            if self.proc.returncode is not None:
                raise RuntimeError('OpenCode server exited')
            self.turn = 'oc-turn-' + uuid.uuid4().hex
            self.interrupted = False
            turn = self.turn
            self.spawn(self.prompt(turn, p))
            return {'turn': {'id': turn}}
        if method == 'turn/interrupt':
            self.check_thread(p)
            if p['turnId'] != self.turn:
                raise ValueError('Stale OpenCode turn interrupt')
            self.interrupt_settled.clear()
            try:
                if await self.http('POST', '/session/' + self.tid + '/abort') is not True:
                    raise RuntimeError('OpenCode abort not acknowledged')
                self.interrupted = True
            finally:
                self.interrupt_settled.set()
            return {}
        raise ValueError('Unsupported OpenCode control: ' + method)

    def check_thread(self, p):
        if not self.tid or p['threadId'] != 'opencode:' + self.tid:
            raise ValueError('OpenCode session identity mismatch')

    async def events(self):
        """Consume native SSE as bounded status metadata; never log arbitrary tool input/output."""
        try:
            port = int(self.base.rsplit(':', 1)[1])
            reader, writer = await asyncio.open_connection('127.0.0.1', port, limit=1024 * 1024)
            self.stream = writer
            writer.write(('GET /event HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Basic '
                          + self.auth + '\r\nAccept: text/event-stream\r\n\r\n').encode())
            await writer.drain()
            status = await reader.readline()
            if b' 200 ' not in status:
                raise RuntimeError('OpenCode event stream rejected')
            headers = {}
            while (line := await reader.readline()) not in (b'\r\n', b''):
                key, value = line.decode().split(':', 1)
                headers[key.lower()] = value.strip().lower()
            chunked = headers.get('transfer-encoding') == 'chunked'
            buffer = b''
            previous, last_emit = None, 0
            while True:
                if chunked:
                    size = int((await reader.readline()).split(b';')[0].strip(), 16)
                    if not size:
                        break
                    if size > 1024 * 1024:
                        raise RuntimeError('OpenCode event exceeds size limit')
                    chunk = await reader.readexactly(size)
                    await reader.readexactly(2)
                else:
                    chunk = await reader.read(65536)
                    if not chunk:
                        break
                buffer += chunk
                if len(buffer) > 2 * 1024 * 1024:
                    raise RuntimeError('OpenCode event buffer exceeds limit')
                while b'\n' in buffer:
                    line, buffer = buffer.split(b'\n', 1)
                    if not line.startswith(b'data: '):
                        continue
                    event = json.loads(line[6:])
                    props = event.get('properties', {})
                    part = props.get('part', {})
                    sid = props.get('sessionID') or part.get('sessionID')
                    if sid == self.tid and self.turn:
                        progress = {'threadId': 'opencode:' + self.tid, 'turnId': self.turn,
                            'type': event.get('type'), 'partType': part.get('type'),
                            'status': props.get('status', {}).get('type') or part.get('state', {}).get('status')}
                        now = asyncio.get_running_loop().time()
                        if progress != previous or now - last_emit >= 1:
                            emit({'method': 'wingman/opencodeProgress', 'params': progress})
                            previous, last_emit = progress, now
        except asyncio.CancelledError:
            raise
        except Exception:
            emit({'method': 'wingman/opencodeStreamLost', 'params': {'threadId': 'opencode:' + self.tid}})
        finally:
            if self.stream:
                self.stream.close()
                await self.stream.wait_closed()

    async def prompt(self, turn, p):
        status, error = 'failed', None
        try:
            parts = p['input']
            if any(part.get('type') != 'text' for part in parts):
                raise ValueError('OpenCode adapter currently supports text input only')
            selected = select_model(await self.http('GET', '/provider'), self.params['model'], self.params['effort'])
            result = await self.http('POST', '/session/' + self.tid + '/message', {
                'model': selected, 'variant': self.params['effort'], 'agent': 'build',
                'system': self.params['developerInstructions'],
                'parts': [{'type': 'text', 'text': part['text']} for part in parts]}, timeout=86400)
            info = result.get('info', {})
            if info.get('error'):
                raise RuntimeError('OpenCode provider turn failed: ' + str(info['error'].get('name', 'unknown')))
            if info.get('modelID') != selected['modelID'] or info.get('providerID') != selected['providerID']:
                raise RuntimeError('OpenCode response model differs from requested model')
            emit({'method': 'wingman/opencodeSelection', 'params': {'threadId': 'opencode:' + self.tid,
                'turnId': turn, 'engine': 'opencode', 'providerID': info['providerID'],
                'modelID': info['modelID'], 'requestedVariant': self.params['effort'],
                'reportedVariant': info.get('variant')}})
            for part in result.get('parts', []):
                if part.get('type') == 'text':
                    emit({'method': 'item/completed', 'params': {'threadId': 'opencode:' + self.tid,
                        'turnId': turn, 'item': {'type': 'agentMessage', 'text': part.get('text', '')}}})
            status = 'completed'
        except Exception as exc:
            error = {'message': str(exc)}
        finally:
            await self.interrupt_settled.wait()
            status = 'interrupted' if self.interrupted else status
            self.turn = None
            emit({'method': 'turn/completed', 'params': {'threadId': 'opencode:' + self.tid,
                'turn': {'id': turn, 'status': status, 'error': error}}})

    async def close(self):
        if self.proc and self.proc.returncode is None:
            if self.tid:
                with contextlib.suppress(Exception):
                    await self.http('POST', '/session/' + self.tid + '/abort', timeout=1)
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(self.proc.wait(), 2)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGKILL)
                await self.proc.wait()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.bridge:
            self.bridge.close()
            await self.bridge.wait_closed()
        if self.temp:
            self.temp.cleanup()
        if self.lock:
            self.lock.close()


async def serve(root, binary, *, worker_factory=Worker):
    worker = worker_factory(root, binary)
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=32 * 1024 * 1024)
    transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    async def dispatch(msg):
        try:
            result = await worker.rpc(msg['method'], msg.get('params', {}))
            emit({'id': msg['id'], 'result': result})
        except Exception as exc:
            emit({'id': msg['id'], 'error': {'message': str(exc)}})

    async def read():
        while line := await reader.readline():
            msg = json.loads(line)
            if 'method' in msg and 'id' in msg:
                worker.spawn(dispatch(msg))
            elif msg.get('id') in worker.pending:
                future = worker.pending[msg['id']]
                if not future.done():
                    future.set_result(msg)
    incoming = asyncio.create_task(read())
    stopping = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait([incoming, stopping], return_when=asyncio.FIRST_COMPLETED)
    finally:
        incoming.cancel()
        stopping.cancel()
        await worker.close()
        transport.close()


def mcp(socket, token, instance):
    import socket as sockets
    for line in sys.stdin:
        msg = json.loads(line)
        if 'id' not in msg:
            continue
        try:
            method = msg['method']
            if method == 'initialize':
                result = {'protocolVersion': msg['params']['protocolVersion'], 'capabilities': {'tools': {}},
                          'serverInfo': {'name': 'wingman', 'version': '1.0.0'}}
            elif method == 'ping':
                result = {}
            elif method in {'tools/list', 'tools/call'}:
                with sockets.socket(sockets.AF_UNIX) as connection:
                    connection.connect(socket)
                    # Stable for this MCP process and original JSON-RPC request; controller dedupes replay.
                    payload = {'token': token, 'method': method, 'params': msg.get('params', {}),
                               'call_id': instance + ':' + str(msg['id'])}
                    connection.sendall((json.dumps(payload) + '\n').encode())
                    response = json.loads(connection.makefile().readline())
                if 'error' in response:
                    raise RuntimeError(response['error'])
                result = response['result']
            else:
                raise ValueError('Unsupported MCP method')
            emit({'jsonrpc': '2.0', 'id': msg['id'], 'result': result})
        except Exception as exc:
            emit({'jsonrpc': '2.0', 'id': msg['id'], 'error': {'code': -32603, 'message': str(exc)}})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root')
    parser.add_argument('--opencode', default='opencode')
    parser.add_argument('--mcp')
    parser.add_argument('--token')
    parser.add_argument('--instance')
    args = parser.parse_args()
    if args.mcp:
        mcp(args.mcp, args.token, args.instance)
    else:
        asyncio.run(serve(args.root, args.opencode))
