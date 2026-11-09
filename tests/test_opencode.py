"""Focused adapter contracts; provider doubles are not live model acceptance."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from wingman.config import Config
from wingman.hosts import Host
from wingman.opencode_worker import Worker, catalog, select_model
from wingman.runtime import Runtime
from wingman.store import Store
from wingman.tools import ToolService


MODEL = 'test-provider/test-terra'
CATALOG = {'connected': ['test-provider'], 'all': [
    {'id': 'test-provider', 'models': {'test-terra': {'variants': {'medium': {}, 'high': {}}}}},
    {'id': 'signed-out', 'models': {'test-terra': {'variants': {'medium': {}}}}}]}


def test_exact_model_variant_and_connected_provider():
    assert list(catalog(CATALOG)) == [MODEL]
    assert select_model(CATALOG, MODEL, 'medium') == {'providerID': 'test-provider', 'modelID': 'test-terra'}
    for model, effort in [('signed-out/test-terra', 'medium'), (MODEL, 'low'), (MODEL, None),
                          ('test-provider/other', 'medium')]:
        with pytest.raises(ValueError):
            select_model(CATALOG, model, effort)


def test_spawn_authorization_immutable_selection_and_replay(tmp_path):
    s = Store(tmp_path)
    try:
        s.set_meta('test_mode', True)
        s.create_project('sample', 'Sample', 'synthetic', 1)
        t = ToolService(s)
        args = {'project_id': 'sample', 'role': 'BackendCoder', 'instance': 'opencode-test',
                'engine': 'opencode', 'model': MODEL, 'effort': 'medium'}
        a = t.call('spawn', 'sample/TechMaster/1', 'wm_spawn', args)
        assert a['engine'] == 'opencode' and a['thread_id'] is None
        assert t.call('spawn', 'sample/TechMaster/1', 'wm_spawn', args) == a
        assert s.agent('BackendCoder', 'sample')['engine'] == 'codex'
        s.enqueue(a['id'], 'Synthetic work', 'sample')
        with pytest.raises(ValueError, match='immutable'):
            t.call('change', 'sample/TechMaster/1', 'wm_spawn', {**args, 'engine': 'codex'})
        with pytest.raises(ValueError):
            t.call('denied', a['id'], 'wm_spawn', {**args, 'instance': 'unauthorized'})
        assert s.one('select engine,model,effort from agents where id=?', (a['id'],)) == {
            'engine': 'opencode', 'model': MODEL, 'effort': 'medium'}
    finally:
        s.db.close()
    reopened = Store(tmp_path)
    try:
        assert reopened.one('select engine from agents where id=?', (a['id'],))['engine'] == 'opencode'
        assert reopened.one('select count(*) n from jobs where agent_id=?', (a['id'],))['n'] == 1
    finally:
        reopened.db.close()


def params(tmp_path):
    return {'cwd': str(tmp_path), 'name': 'Wingman · synthetic', 'dynamicTools': [],
            'model': MODEL, 'effort': 'medium', 'developerInstructions': 'Synthetic test only'}


def fake_worker(tmp_path, monkeypatch):
    worker = Worker(tmp_path, 'never-executed')
    calls = []
    async def start(p):
        worker.proc = SimpleNamespace(returncode=None)
    async def http(method, path, body=None, **kwargs):
        calls.append((method, path, body))
        if path == '/provider':
            return CATALOG
        if path == '/session':
            return {'id': 'ses_Synthetic', 'directory': str(tmp_path)}
        if path == '/session/ses_Synthetic':
            return {'id': 'ses_Synthetic', 'directory': str(tmp_path)}
        if path.endswith('/abort'):
            return True
        if path.endswith('/message'):
            return {'info': {'providerID': 'test-provider', 'modelID': 'test-terra'},
                    'parts': [{'type': 'text', 'text': 'Synthetic completion'}]}
        raise AssertionError(path)
    async def events():
        return
    monkeypatch.setattr(worker, 'start_server', start)
    monkeypatch.setattr(worker, 'http', http)
    monkeypatch.setattr(worker, 'events', events)
    return worker, calls


@pytest.mark.asyncio
async def test_start_prompt_completion_and_engine_isolation(tmp_path, monkeypatch):
    worker, calls = fake_worker(tmp_path, monkeypatch)
    emitted = []
    monkeypatch.setattr('wingman.opencode_worker.emit', emitted.append)
    result = await worker.rpc('thread/start', params(tmp_path))
    assert result['thread']['id'] == 'opencode:ses_Synthetic'
    with pytest.raises(ValueError, match='identity'):
        await worker.rpc('turn/start', {'threadId': 'codex-thread', 'input': []})
    turn = await worker.rpc('turn/start', {'threadId': result['thread']['id'],
                                          'input': [{'type': 'text', 'text': 'Synthetic'}]})
    await asyncio.gather(*list(worker.tasks))
    assert emitted[-1]['params']['turn'] == {'id': turn['turn']['id'], 'status': 'completed', 'error': None}
    message = next(body for method, path, body in calls if path.endswith('/message'))
    assert message['variant'] == 'medium' and message['model']['modelID'] == 'test-terra'
    assert message['system'] == 'Synthetic test only'


@pytest.mark.asyncio
async def test_resume_checks_workspace_and_aborts_before_replay(tmp_path, monkeypatch):
    worker, calls = fake_worker(tmp_path, monkeypatch)
    response = await worker.rpc('thread/resume', {**params(tmp_path), 'threadId': 'opencode:ses_Synthetic'})
    assert response['thread']['id'] == 'opencode:ses_Synthetic'
    assert calls[-1][:2] == ('POST', '/session/ses_Synthetic/abort')
    assert not any(path.endswith('/message') for _, path, _ in calls)
    await asyncio.gather(*list(worker.tasks))
    other, calls = fake_worker(tmp_path, monkeypatch)
    original = other.http
    async def foreign(method, path, body=None, **kwargs):
        if path == '/session/ses_Synthetic':
            return {'id': 'ses_Synthetic', 'directory': '/another-workspace'}
        return await original(method, path, body, **kwargs)
    monkeypatch.setattr(other, 'http', foreign)
    with pytest.raises(ValueError, match='another workspace'):
        await other.rpc('thread/resume', {**params(tmp_path), 'threadId': 'opencode:ses_Synthetic'})


@pytest.mark.asyncio
async def test_interrupt_is_owned_and_error_is_terminal(tmp_path, monkeypatch):
    worker, calls = fake_worker(tmp_path, monkeypatch)
    emitted = []
    monkeypatch.setattr('wingman.opencode_worker.emit', emitted.append)
    await worker.rpc('thread/start', params(tmp_path))
    gate = asyncio.Event()
    original = worker.http
    async def blocked(method, path, body=None, **kwargs):
        if path.endswith('/message'):
            await gate.wait()
            raise RuntimeError('Synthetic provider failure')
        return await original(method, path, body, **kwargs)
    monkeypatch.setattr(worker, 'http', blocked)
    result = await worker.rpc('turn/start', {'threadId': 'opencode:ses_Synthetic', 'input': []})
    with pytest.raises(ValueError, match='Stale'):
        await worker.rpc('turn/interrupt', {'threadId': 'opencode:ses_Synthetic', 'turnId': 'foreign'})
    await worker.rpc('turn/interrupt', {'threadId': 'opencode:ses_Synthetic', 'turnId': result['turn']['id']})
    gate.set()
    await asyncio.gather(*list(worker.tasks))
    assert emitted[-1]['params']['turn']['status'] == 'interrupted'
    assert worker.turn is None
    await worker.rpc('turn/start', {'threadId': 'opencode:ses_Synthetic', 'input': []})
    await asyncio.gather(*list(worker.tasks))
    assert emitted[-1]['params']['turn']['status'] == 'failed'


@pytest.mark.asyncio
async def test_tool_bridge_binds_identity_and_routes_dispatcher_dedupe(tmp_path, monkeypatch):
    s = Store(tmp_path)
    try:
        s.set_meta('test_mode', True)
        s.create_project('sample', 'Sample', 'synthetic', 1)
        actor = s.agent('BackendCoder', 'sample', 'opencode')
        s.execute("update agents set engine='opencode',thread_id='opencode:ses_Synthetic' where id=?", (actor['id'],))
        runtime = Runtime(Config(root=tmp_path), s)
        worker = Worker(tmp_path, 'never-executed')
        worker.tid, worker.turn = 'ses_Synthetic', 'owned-turn'
        worker.tools = {'wm_status': {'name': 'wm_status'}}
        tasks = []
        def emit(msg):
            async def respond():
                reply = await runtime.on_request(msg)
                worker.pending[msg['id']].set_result({'result': reply})
            tasks.append(asyncio.create_task(respond()))
        monkeypatch.setattr('wingman.opencode_worker.emit', emit)
        class Writer:
            def __init__(self):
                self.data = b''
            def write(self, data): self.data += data
            async def drain(self): pass
            def close(self): pass
            async def wait_closed(self): pass
        async def request(token, name='wm_status'):
            reader, writer = asyncio.StreamReader(), Writer()
            reader.feed_data((json.dumps({'token': token, 'method': 'tools/call', 'call_id': 'stable-call',
                                         'params': {'name': name, 'arguments': {}}}) + '\n').encode())
            reader.feed_eof()
            await worker.tool_request(reader, writer)
            return json.loads(writer.data)
        assert 'error' in await request('wrong')
        assert 'error' in await request(worker.token, 'wm_spawn')
        first = await request(worker.token)
        assert first == await request(worker.token)
        assert s.one('select count(*) n from tool_calls')['n'] == 1
        assert first['result']['isError'] is False
        await asyncio.gather(*tasks)
    finally:
        s.db.close()


@pytest.mark.asyncio
async def test_native_chunked_status_stream_filters_other_session(tmp_path, monkeypatch):
    worker = Worker(tmp_path, 'never-executed')
    worker.base, worker.tid, worker.turn = 'http://127.0.0.1:1234', 'ses_Synthetic', 'owned'
    events = [{'type': 'session.status', 'properties': {'sessionID': sid, 'status': {'type': 'busy'}}}
              for sid in ['ses_Foreign', 'ses_Synthetic']]
    payload = ''.join('data: ' + json.dumps(e) + '\n\n' for e in events).encode()
    reader = asyncio.StreamReader()
    reader.feed_data(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
                     + hex(len(payload))[2:].encode() + b'\r\n' + payload + b'\r\n0\r\n\r\n')
    reader.feed_eof()
    class Writer:
        def write(self, data): pass
        async def drain(self): pass
        def close(self): pass
        async def wait_closed(self): pass
    async def connect(*args, **kwargs): return reader, Writer()
    emitted = []
    monkeypatch.setattr(asyncio, 'open_connection', connect)
    monkeypatch.setattr('wingman.opencode_worker.emit', emitted.append)
    await worker.events()
    assert len(emitted) == 1
    assert emitted[0]['params']['status'] == 'busy'


def test_remote_opencode_keeps_codex_transport_selection():
    host = Host('worker', '/home/worker/workspace/test', 2, ssh_target='worker@example.invalid',
                launcher='/home/worker/workspace/wingman/remote_launcher.py', opencode_bin='opencode-custom')
    assert 'opencode-custom' in host.command('opencode')[-1]
    assert '--opencode' not in host.command()[-1]


@pytest.mark.parametrize('recovery', ['recover', 'recover_host'])
def test_uncertain_opencode_job_never_replays_while_codex_recovers(tmp_path, recovery):
    s = Store(tmp_path)
    try:
        s.set_meta('test_mode', True)
        s.create_project('sample', 'Sample', 'synthetic', 1)
        oc = s.agent('BackendCoder', 'sample', 'opencode')
        cx = s.agent('BackendCoder', 'sample')
        s.execute("update agents set engine='opencode',thread_id='opencode:ses_Synthetic' where id=?", (oc['id'],))
        jobs = [s.enqueue(a['id'], 'Synthetic work', 'sample') for a in [oc, cx]]
        for job in jobs:
            s.execute("update jobs set state='running',attempts=1,turn_id='owned-turn' where id=?", (job['id'],))
        getattr(s, recovery)(*(['mac'] if recovery == 'recover_host' else []))
        assert s.one('select state from jobs where id=?', (jobs[0]['id'],))['state'] == 'failed'
        assert s.one('select state from jobs where id=?', (jobs[1]['id'],))['state'] == 'queued'
        assert s.one('select thread_id from agents where id=?', (oc['id'],))['thread_id'] == 'opencode:ses_Synthetic'
        assert 'No automatic replay' in s.one("select body from jobs where kind='failure'")['body']
    finally:
        s.db.close()


@pytest.mark.asyncio
async def test_worker_shutdown_terminates_owned_group_and_releases_lock(tmp_path, monkeypatch):
    worker = Worker(tmp_path, 'never-executed')
    signals = []
    class Proc:
        pid, returncode = 123456789, None
        async def wait(self):
            self.returncode = 0
            return 0
    worker.proc = Proc()
    worker.lock = (tmp_path / 'owned.lock').open('w')
    lock = worker.lock
    monkeypatch.setattr('wingman.opencode_worker.os.killpg', lambda pid, sig: signals.append((pid, sig)))
    await worker.close()
    assert signals and signals[0][0] == worker.proc.pid
    assert lock.closed and worker.proc.returncode == 0


def test_existing_codex_tool_schema_can_spawn_explicit_configured_runtime(tmp_path):
    from wingman.config import validate_agent_runtimes
    s = Store(tmp_path)
    try:
        s.set_meta('test_mode', True)
        s.create_project('sample', 'Sample', 'synthetic', 1)
        selection = {'engine': 'opencode', 'model': MODEL, 'effort': 'medium'}
        presets = validate_agent_runtimes({'sample/BackendCoder/oc': selection})
        Runtime(Config(root=tmp_path, agent_runtimes=presets), s)
        actor = ToolService(s).call('legacy-schema', 'sample/TechMaster/1', 'wm_spawn',
                                   {'project_id': 'sample', 'role': 'BackendCoder', 'instance': 'oc'})
        assert actor['engine'] == 'opencode' and actor['effort'] == 'medium'
        assert s.agent('Butler')['engine'] == 'codex'
        with pytest.raises(ValueError):
            validate_agent_runtimes({'Butler': selection})
    finally:
        s.db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('engine', ['opencode', 'claude'])
async def test_runtime_owned_job_keeps_engine_model_and_closes_before_release(tmp_path, monkeypatch, engine):
    s = Store(tmp_path)
    calls = []
    class Adapter:
        def __init__(self, config, event, request, host=None):
            self.event, self.host = event, host
            self.proc = SimpleNamespace(returncode=None)
        async def start(self): calls.append(('start', self.host.id))
        async def close(self):
            # Capacity claim is held until this engine's process is stopped.
            assert s.one('select state from jobs where id=?', (job['id'],))['state'] == 'running'
            calls.append(('close', None))
        async def rpc(self, method, p):
            calls.append((method, p))
            if method == 'thread/start': return {'thread': {'id': engine + ':ses_Synthetic'}}
            if method == 'turn/start':
                await self.event({'method': 'turn/completed', 'params': {'threadId': p['threadId'],
                    'turn': {'id': 'oc-turn-synthetic', 'status': 'completed'}}})
                return {'turn': {'id': 'oc-turn-synthetic'}}
            raise AssertionError(method)
    monkeypatch.setattr('wingman.runtime.' + ('Claude' if engine == 'claude' else 'OpenCode'), Adapter)
    try:
        s.set_meta('test_mode', True)
        s.create_project('sample', 'Sample', 'synthetic', 1)
        actor = s.agent('BackendCoder', 'sample', 'oc')
        s.execute("update agents set engine=?,model=?,effort=? where id=?",
                  (engine, MODEL, 'medium' if engine == 'opencode' else None, actor['id']))
        job = s.enqueue(actor['id'], 'Synthetic task', 'sample')
        s.execute("update jobs set state='running',attempts=1 where id=?", (job['id'],))
        runtime = Runtime(Config(root=tmp_path, model='codex-default', reasoning_effort='high'), s)
        runtime.online = runtime.host_online['mac'] = True
        await runtime.run_job(s.one('select * from jobs where id=?', (job['id'],)))
        assert s.one('select state from jobs where id=?', (job['id'],))['state'] == 'completed'
        thread = next(p for method, p in calls if method == 'thread/start')
        turn = next(p for method, p in calls if method == 'turn/start')
        assert thread['model'] == MODEL and thread['effort'] == ('medium' if engine == 'opencode' else None)
        assert 'model' not in turn and 'effort' not in turn
        assert not runtime.openclients and calls[-1][0] == 'close'
    finally:
        s.db.close()
