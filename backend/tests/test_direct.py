import asyncio
import pytest
from fastapi.testclient import TestClient
from support import config_for
from wingman.api.app import create_app
from wingman.application.direct import DirectRuntime
from wingman.persistence.journal import Journal


class Session:
    calls = []
    def __init__(self, config, journal, identity, role, session_key, cwd, callback, **kwargs):
        self.role, self.key, self.kwargs = role, session_key, kwargs
        self.calls.append(self)
    async def run(self, prompt):
        return self.role + ': database context=' + str('remember this' in prompt)


def test_lead_worker_ownership_history_runtime_and_restart(tmp_path):
    config = config_for(tmp_path)
    with TestClient(create_app(config, session_factory=Session)) as client:
        payload = {'request_id': 'r1', 'conversation_id': 'c1', 'text': 'remember this'}
        result = client.post('/api/chat', json={**payload, 'agent': 'Lead'}).json()
        assert result['reply']['actor'] == 'Lead@node-a'
        assert client.post('/api/chat', json={**payload, 'agent': 'Lead'}).json() == result
        assert client.post('/api/chat', json={**payload, 'agent': 'Lead', 'request_id': 'r2', 'runtime': 'codex-worker'}).status_code == 409
        assert client.get('/api/chat/c1').json()['events'] == []
        assert client.get('/cluster/events?network_id=default').json()['ids'] == []
        worker = client.post('/api/workers', json={'title': 'sample app', 'runtime': 'codex-worker'}).json()
        mid = worker['id']
        result = client.post(f'/api/workers/{mid}/chat', json={**payload, 'request_id': 'r3'}).json()
        assert result['reply']['actor'] == mid + '@node-a'
        assert Session.calls[-1].kwargs['selection']['capabilities'] == ['memory', 'configure']
        assert Session.calls[-1].kwargs['runtime'] == 'codex-worker'
        assert client.get('/api/workers?query=remember').json()['workers'][0]['id'] == mid
        for invalid in ['Wingman:c1', 'ses_desktop_thread', 'task-1:run:1']:
            assert client.post(f'/api/workers/{invalid}/chat', json=payload).status_code == 409
        assert client.post('/api/workers', json={'title': 'bad', 'directory': '../escape'}).status_code == 409
    with TestClient(create_app(config, session_factory=Session)) as client:
        assert len(client.get(f'/api/workers/{mid}').json()['events']) == 2
        result = client.post(f'/api/workers/{mid}/chat', json={**payload, 'request_id': 'r4', 'text': 'continue'}).json()
        assert result['reply']['text'].endswith('True')
        assert len(result['events']) == 4


@pytest.mark.asyncio
async def test_lead_tool_never_uses_task_or_unmanaged_thread_registry(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = DirectRuntime(config, journal, session_factory=Session)
    try:
        journal.set('thread:Wingman:secret', 'off-limits')
        assert await runtime.tool('wm_workers', {'operation': 'search', 'query': ''}) == []
        with pytest.raises(ValueError, match='only their owned'):
            await runtime.tool('wm_tasks', {'operation': 'list'})
        created = await runtime.tool('wm_workers', {'operation': 'create', 'title': 'new work', 'text': 'remember this'})
        assert created['result']['reply']['actor'] == created['id'] + '@node-a'
        await runtime.tool('wm_workers', {'operation': 'append', 'worker_id': created['id'], 'text': 'continue'})
        assert len((await runtime.tool('wm_workers', {'operation': 'get', 'worker_id': created['id']}))['events']) == 4
    finally:
        await runtime.close()
        journal.close()


def test_worker_runtime_can_be_chosen_before_first_turn_and_restores_in_history(tmp_path):
    config = config_for(tmp_path)
    with TestClient(create_app(config, session_factory=Session)) as client:
        value = client.post('/api/workers', json={'title': 'Choose before start'}).json()
        mid = value['id']
        payload = dict(request_id='r1', conversation_id=mid, text='Start', runtime='codex-worker')
        assert client.post(f'/api/workers/{mid}/chat', json=payload).status_code == 200
        assert client.get(f'/api/workers/{mid}').json()['selection']['runtime'] == 'codex-worker'
        assert client.post(f'/api/workers/{mid}/chat', json={**payload, 'request_id': 'r2', 'runtime': None}).status_code == 200
        assert client.post(f'/api/workers/{mid}/chat', json={**payload, 'request_id': 'r3', 'runtime': 'opencode-worker'}).status_code == 409
        lead = dict(request_id='e1', conversation_id='lead1', text='Start', runtime='codex-worker')
        assert client.post('/api/chat', json={**lead, 'agent': 'Lead'}).status_code == 200
        assert client.get('/api/chat/lead1?agent=Lead').json()['runtime'] == 'codex-worker'


@pytest.mark.asyncio
async def test_lead_create_cannot_publish_an_unstarted_worker_without_its_task(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = DirectRuntime(config, journal, session_factory=Session)
    try:
        with pytest.raises(ValueError, match='complete initial task'):
            await runtime.tool('wm_workers', {'operation': 'create', 'title': 'Missing task'})
        assert runtime.workers() == []
        created = await runtime.tool('wm_workers', {'operation': 'create', 'title': 'Started task', 'text': 'remember this'})
        assert created['result']['reply']['text'] == 'Worker: database context=True'
        assert len(runtime.events('worker:' + created['id'])) == 2
    finally:
        await runtime.close()
        journal.close()


@pytest.mark.asyncio
async def test_worker_tool_binds_request_ids_instead_of_reusing_parent_input(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = DirectRuntime(config, journal, session_factory=Session)
    try:
        await runtime.chat('Parent request', 'parent-input', 'lead-conversation')
        created = await runtime.tool('wm_workers', {'operation': 'create', 'title': 'Child',
            'text': 'remember this', 'request_id': 'parent-input'})
        assert created['result']['reply']['text'] == 'Worker: database context=True'
        await runtime.tool('wm_workers', {'operation': 'append', 'worker_id': created['id'],
            'text': 'Continue', 'request_id': 'parent-input'})
        assert len(runtime.events('worker:' + created['id'])) == 4
        assert len(runtime.events('direct:Lead:lead-conversation')) == 2
    finally:
        await runtime.close()
        journal.close()


@pytest.mark.asyncio
async def test_lead_charter_and_runtime_use_the_same_persisted_session_directory(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    original = tmp_path / 'original-lead'
    original.mkdir()
    journal.set('thread:direct:Lead:chat', 'owned-thread')
    journal.set('thread-directory:direct:Lead:chat', {'thread_id': 'owned-thread', 'cwd': str(original)})
    calls = []
    class Capture:
        def __init__(self, config, journal, identity, role, session_key, cwd, callback, **kwargs):
            from wingman.application.session import session_directory
            cwd = session_directory(journal, session_key, cwd)
            calls.append((cwd, kwargs))
        async def run(self, prompt): return 'OK'
    direct = DirectRuntime(config, journal, session_factory=Capture)
    try:
        result = await direct.chat('Hello', 'request', 'chat')
        assert result['reply']['text'] == 'OK'
        assert calls[0][0] == original
        assert calls[0][1]['direct'] is True
    finally:
        journal.close()
