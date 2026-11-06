import asyncio
import json
import sqlite3
import time
from types import SimpleNamespace
import pytest
from wingman.config import Config
from wingman.hosts import Host
from wingman.store import Store
from wingman.tools import ToolService
from wingman.runtime import Runtime
from wingman.remote_launcher import sync_files


def setup(tmp_path):
    s = Store(tmp_path)
    s.set_meta('test_mode', True)
    s.create_project('existing', 'Existing', 'already delivered', 1)
    s.execute("update agents set thread_id='retained-thread' where id='existing/ProductMaster/1'")
    hosts = {'mac': Host('mac', str(tmp_path), 2),
             'linux-worker': Host('linux-worker', '/srv/wingman/workspaces', 2,
                               ssh_target='worker@compute.example.invalid', launcher='/runner.py')}
    runtime = Runtime(Config(root=tmp_path, hosts=hosts, default_project_host='linux-worker', concurrency=4), s)
    s.create_project('remote', 'Remote', 'new heavy work', 1)
    return s, runtime


def test_new_projects_prefer_remote_without_migrating_old_threads(tmp_path):
    s, r = setup(tmp_path)
    try:
        assert s.one("select host_id from projects where id='existing'")['host_id'] == 'mac'
        a = s.one("select * from agents where id='existing/ProductMaster/1'")
        assert (a['host_id'], a['thread_id']) == ('mac', 'retained-thread')
        assert s.one("select host_id from projects where id='remote'")['host_id'] == 'linux-worker'
        assert s.agent('BackendCoder', 'remote')['host_id'] == 'linux-worker'
        assert s.agent('Butler')['host_id'] == 'mac'
        status = ToolService(s).call('read', 'ProjectMaster', 'wm_status', {})
        remote = next(p for p in status['projects'] if p['id'] == 'remote')
        assert remote['execution_workspace'] == '/srv/wingman/workspaces/remote'
    finally:
        s.db.close()


@pytest.mark.asyncio
async def test_host_limits_reserve_mac_for_butler_and_hold_offline_jobs(tmp_path):
    s, r = setup(tmp_path)
    s.execute('delete from jobs')
    for pid in ['existing', 'remote']:
        for instance in ['1', '2', '3']:
            s.enqueue(s.agent('BackendCoder', pid, instance)['id'], 'long work', pid)
    r.online = True
    started = []
    gate = asyncio.Event()
    async def run(job):
        started.append(job['agent_id'])
        await gate.wait()
    r.run_job = run
    task = asyncio.create_task(r.schedule())
    async def until(count):
        async with asyncio.timeout(3):
            while len(started) < count:
                await asyncio.sleep(.01)
    try:
        await until(1)
        await asyncio.sleep(.35)
        assert len(started) == 1
        assert all(a.startswith('existing/') for a in started)
        assert s.one("select count(*) n from jobs where project_id='remote' and state='queued'")['n'] == 3
        r.host_online['linux-worker'] = True
        await until(3)
        await asyncio.sleep(.35)
        assert sum(a.startswith('remote/') for a in started) == 2
        s.enqueue('Butler', 'human request')
        await until(4)
        assert 'Butler' in started
        assert len(started) == 4
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        for t in list(r.active): t.cancel()
        await asyncio.gather(*r.active, return_exceptions=True)
        s.db.close()


@pytest.mark.asyncio
async def test_remote_thread_uses_remote_workspace_and_client(tmp_path):
    s, r = setup(tmp_path)
    calls = []
    class Client:
        async def rpc(self, method, params):
            calls.append((method, params))
            return {'thread': {'id': 'remote-provider-thread'}} if method == 'thread/start' else {}
    async def mirror(pid): calls.append(('mirror', pid))
    r.clients['linux-worker'] = Client()
    r.models['linux-worker'] = 'test-model'
    r.mirror = mirror
    try:
        actor = s.one("select * from agents where id='remote/ProductMaster/1'")
        assert await r.ensure_thread(actor) == 'remote-provider-thread'
        params = next(p for m, p in calls if m == 'thread/start')
        assert params['cwd'] == '/srv/wingman/workspaces/remote'
        assert 'execution host is linux-worker' in params['developerInstructions']
        assert not (tmp_path / 'home').exists()
        assert ('mirror', 'remote') in calls
    finally: s.db.close()


@pytest.mark.asyncio
async def test_configured_model_and_effort_override_existing_thread(tmp_path):
    s, r = setup(tmp_path)
    s.execute('delete from jobs')
    actor = 'remote/ProductMaster/1'
    s.execute('update agents set thread_id=? where id=?', ('existing-thread', actor))
    r.loaded.add(actor)
    r.config.model = 'gpt-6.1-sol'
    r.config.reasoning_effort = 'medium'
    s.enqueue(actor, 'continue work', 'remote')
    job = s.claim_job(allowed_hosts=['linux-worker'])
    calls = []

    class Client:
        async def rpc(self, method, params):
            calls.append((method, params))
            r.turn_done[('linux-worker', 'test-turn')] = {'status': 'completed'}
            return {'turn': {'id': 'test-turn'}}

    r.clients['linux-worker'] = Client()
    try:
        await r.run_job(job)
        (method, params), = calls
        assert (method, params['threadId']) == ('turn/start', 'existing-thread')
        assert (params['model'], params['effort']) == ('gpt-6.1-sol', 'medium')
    finally:
        s.db.close()


@pytest.mark.asyncio
async def test_remote_cannot_impersonate_mac_thread_and_turn_ids_are_scoped(tmp_path):
    s, r = setup(tmp_path)
    try:
        response = await r.on_request({'method': 'item/tool/call', 'params': {
            'threadId': 'retained-thread', 'tool': 'wm_project_create', 'arguments': {}}}, 'linux-worker')
        assert response['success'] is False
        for host in ['mac', 'linux-worker']:
            await r.on_event({'method': 'turn/completed', 'params': {'turn': {'id': 'same-id', 'status': 'completed'}}}, host)
        assert len(r.turn_done) == 2
    finally: s.db.close()


def test_remote_mirror_validates_whole_batch_and_rejects_escape(tmp_path):
    good = {'path': 'alpha/DIRECTIVES/SPECS/PRODUCT.md', 'content': 'canonical v1'}
    for path in ['.secret', 'ProjectTracker/wingman.sqlite3', '../outside.md', '/tmp/out.md',
                 'alpha/DIRECTIVES/../../../out.md', 'alpha/source.py']:
        with pytest.raises(ValueError):
            sync_files(tmp_path, {'files': [good, {'path': path, 'content': 'bad'}]})
        assert not (tmp_path / good['path']).exists()
    sync_files(tmp_path, {'files': [good]})
    assert (tmp_path / good['path']).read_text() == 'canonical v1'
    sync_files(tmp_path, {'files': [{**good, 'content': 'canonical v2'}]})
    assert (tmp_path / good['path']).read_text() == 'canonical v2'


def test_old_database_gets_mac_host_without_resetting_identity(tmp_path):
    folder = tmp_path / 'ProjectTracker'
    folder.mkdir()
    db = sqlite3.connect(folder / 'wingman.sqlite3')
    db.executescript('''
    create table projects(id text primary key,name text,request text,chat_id integer,status text,summary text,created real,updated real);
    create table agents(id text primary key,role text,project_id text,thread_id text unique,state text,last_activity real,last_message text,error text);
    insert into projects values('old','Old','request',1,'completed','done',0,0);
    insert into agents values('old/ProductMaster/1','ProductMaster','old','old-thread','idle',0,'done',null);
    ''')
    db.close()
    s = Store(tmp_path)
    try:
        assert s.one("select host_id from projects where id='old'")['host_id'] == 'mac'
        assert s.one("select thread_id,host_id from agents where id='old/ProductMaster/1'") == {'thread_id': 'old-thread', 'host_id': 'mac'}
    finally: s.db.close()


def test_ssh_keeps_strict_identity_checks():
    host = Host('linux-worker', '/tmp/wingman', 6, ssh_target='worker@compute.example.invalid', launcher='/runner.py')
    assert 'StrictHostKeyChecking=yes' in host.command()
    with pytest.raises(ValueError):
        Host('bad', '/tmp', 1, ssh_target='-oProxyCommand=bad', launcher='/runner.py')


@pytest.mark.asyncio
async def test_retry_loop_survives_failures_and_fences_old_session(tmp_path, monkeypatch):
    s, r = setup(tmp_path)
    starts = []
    class Client:
        def __init__(self, config, event, request, host):
            self.on_event, self.on_request = event, request
            self.proc = SimpleNamespace(pid=123)
        async def start(self):
            starts.append(time.monotonic())
            if len(starts) < 3:
                raise ConnectionError('SSH unavailable')
        async def rpc(self, *_):
            return {'data': [{'model': 'default', 'isDefault': True}]}
        async def close(self): pass
    async def sync(*_): pass
    monkeypatch.setattr('wingman.runtime.Codex', Client)
    monkeypatch.setattr(Host, 'sync', sync)
    r.config.host_retry_seconds, r.config.host_retry_max_seconds = .02, .03
    r.loaded.update({'existing/ProductMaster/1', 'remote/ProductMaster/1'})
    r.turn_done[('linux-worker', 'old-turn')] = {}
    r.turn_done[('mac', 'local-turn')] = {}
    old_mac, old_remote = r.clients['mac'], r.clients['linux-worker']
    task = None
    try:
        await r.start_host('linux-worker')
        assert not r.host_online['linux-worker']
        health = s.meta('execution_hosts')['linux-worker']
        assert health['retry_attempts'] == 1 and health['next_retry_at'] > time.time()
        task = asyncio.create_task(r.reconnect_hosts())
        async with asyncio.timeout(3):
            while not r.host_online['linux-worker']:
                await asyncio.sleep(.005)
        assert len(starts) == 3 and starts[1] - starts[0] >= .02
        assert starts[2] - starts[1] >= .03
        assert r.clients['mac'] is old_mac
        assert r.loaded == {'existing/ProductMaster/1'}
        assert set(r.turn_done) == {('mac', 'local-turn')}
        assert r.retry_attempts['linux-worker'] == 0 and r.next_retry_at['linux-worker'] is None
        await old_remote.on_event({'method': 'wingman/runtimeExited'})
        assert r.host_online['linux-worker']
        with pytest.raises(RuntimeError, match='Stale'):
            await old_remote.on_request({'method': 'item/tool/call'})
        assert len(s.rows("select * from events where kind='host.start_error'")) == 2
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await r.close()
        s.db.close()


@pytest.mark.asyncio
async def test_disconnect_keeps_claim_until_cleanup_then_recovers_only_remote(tmp_path, monkeypatch):
    s, r = setup(tmp_path)
    s.execute('delete from jobs')
    actor = 'remote/ProductMaster/1'
    s.enqueue(actor, 'original work', 'remote')
    remote_job = s.claim_job(allowed_hosts=['linux-worker'])
    s.enqueue('ProjectMaster', 'local work')
    local_job = s.claim_job(allowed_hosts=['mac'])
    r.loaded.add(actor)
    r.host_online['linux-worker'] = True
    gate = asyncio.Event()
    cleaned = []
    class Client:
        async def rpc(self, *_):
            gate.set()
            return {'turn': {'id': 'interrupted-turn'}}
        async def close(self): cleaned.append('closed')
        async def start(self): raise ConnectionError('still unavailable')
    r.clients['linux-worker'] = Client()
    monkeypatch.setattr(r, 'new_client', lambda _: Client())
    task = asyncio.create_task(r.run_job(remote_job))
    try:
        await gate.wait()
        await r.on_event({'method': 'wingman/runtimeExited'}, 'linux-worker')
        await task
        assert s.one('select state from jobs where id=?', (remote_job['id'],))['state'] == 'running'
        await r.start_host('linux-worker')
        recovered = s.one('select * from jobs where id=?', (remote_job['id'],))
        assert cleaned and recovered['state'] == 'queued' and recovered['attempts'] == 1
        assert recovered['turn_id'] is None and 'Inspect durable state' in recovered['body']
        assert s.one('select state from jobs where id=?', (local_job['id'],))['state'] == 'running'
        # Repeated SSH failures do not consume model execution attempts or append warnings.
        await r.start_host('linux-worker')
        assert s.one('select * from jobs where id=?', (remote_job['id'],)) == recovered
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        s.db.close()


def test_host_recovery_bounds_interrupted_execution_attempts(tmp_path):
    s, r = setup(tmp_path)
    try:
        s.execute('delete from jobs')
        actor = 'remote/ProductMaster/1'
        s.enqueue(actor, 'original work', 'remote')
        job = s.claim_job(allowed_hosts=['linux-worker'])
        s.execute('update jobs set attempts=3 where id=?', (job['id'],))
        s.recover_host('linux-worker')
        assert s.one('select state from jobs where id=?', (job['id'],))['state'] == 'failed'
        assert s.one('select state from agents where id=?', (actor,))['state'] == 'error'
        assert s.one("select count(*) n from jobs where agent_id='ProjectMaster' and kind='failure'")['n'] == 1
        s.recover_host('linux-worker')
        assert s.one("select count(*) n from jobs where agent_id='ProjectMaster' and kind='failure'")['n'] == 1
    finally: s.db.close()


@pytest.mark.asyncio
async def test_retry_loop_cancels_during_connection_on_shutdown(tmp_path, monkeypatch):
    s, r = setup(tmp_path)
    entered = asyncio.Event()
    closed = []
    class Client:
        async def close(self): closed.append(True)
        async def start(self):
            entered.set()
            await asyncio.Event().wait()
    monkeypatch.setattr(r, 'new_client', lambda _: Client())
    task = asyncio.create_task(r.reconnect_hosts())
    try:
        await entered.wait()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await r.close()
        assert closed and not r.connecting['linux-worker']
    finally: s.db.close()


@pytest.mark.asyncio
async def test_coordinator_starts_without_waiting_for_workers(tmp_path, monkeypatch):
    s, r = setup(tmp_path)
    entered = asyncio.Event()

    async def start_host(host_id):
        if host_id == 'mac':
            r.host_online[host_id] = True
            r.model = 'default'
            r.codex.proc = SimpleNamespace(pid=123)
        else:
            entered.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(r, 'start_host', start_host)
    try:
        await asyncio.wait_for(r.start(wait_for_workers=False), 1)
        assert not entered.is_set()
        watcher = asyncio.create_task(r.reconnect_hosts())
        try:
            await asyncio.wait_for(entered.wait(), 1)
            assert not r.host_online['linux-worker']
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
    finally:
        s.db.close()


@pytest.mark.asyncio
async def test_heartbeat_retries_when_transport_cleanup_fails(tmp_path, monkeypatch):
    s, r = setup(tmp_path)
    host_id = 'linux-worker'
    r.host_online[host_id] = True
    r.config.host_retry_seconds = .02

    class BrokenClient:
        closing_failed = False

        async def rpc(self, *_, **__):
            raise ConnectionError('SSH heartbeat failed')

        async def close(self):
            if not self.closing_failed:
                self.closing_failed = True
                raise PermissionError('Cannot signal old transport')

    class ReadyClient:
        proc = SimpleNamespace(pid=123)

        async def close(self): pass
        async def start(self): pass
        async def rpc(self, *_): return {'data': [{'model': 'default', 'isDefault': True}]}

    async def sync(*_): pass

    r.clients[host_id] = BrokenClient()
    monkeypatch.setattr(r, 'new_client', lambda _: ReadyClient())
    monkeypatch.setattr(Host, 'sync', sync)
    task = asyncio.create_task(r.reconnect_hosts())
    try:
        async with asyncio.timeout(2):
            while not s.rows("select 1 from events where kind='host.ready'"):
                await asyncio.sleep(.005)
        assert r.host_online[host_id]
        assert s.rows("select 1 from events where kind='host.start_error'")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await r.close()
        s.db.close()


@pytest.mark.asyncio
async def test_connection_lost_during_mirror_never_publishes_ready(tmp_path, monkeypatch):
    s, r = setup(tmp_path)
    class Client:
        async def close(self): pass
        async def start(self): pass
        async def rpc(self, *_): return {'data': [{'model': 'default', 'isDefault': True}]}
    async def sync(*_):
        await r.on_event({'method': 'wingman/runtimeExited'}, 'linux-worker')
    monkeypatch.setattr(r, 'new_client', lambda _: Client())
    monkeypatch.setattr(Host, 'sync', sync)
    try:
        await r.start_host('linux-worker')
        assert not r.host_online['linux-worker']
        assert r.next_retry_at['linux-worker'] is not None
        assert 'initialization' in r.host_errors['linux-worker']
        assert not s.rows("select * from events where kind='host.ready'")
    finally: s.db.close()
