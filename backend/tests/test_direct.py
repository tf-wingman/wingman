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


def test_ego_minion_ownership_history_runtime_and_restart(tmp_path):
    config = config_for(tmp_path)
    with TestClient(create_app(config, session_factory=Session)) as client:
        payload = {'request_id': 'r1', 'conversation_id': 'c1', 'text': 'remember this'}
        result = client.post('/api/ego/chat', json=payload).json()
        assert result['reply']['actor'] == 'Ego@node-a'
        assert client.post('/api/ego/chat', json=payload).json() == result
        assert client.post('/api/ego/chat', json={**payload, 'request_id': 'r2', 'backend': 'codex'}).status_code == 409
        assert client.get('/api/chat/c1').json()['events'] == []
        assert client.get('/cluster/events?network_id=default').json()['ids'] == []
        minion = client.post('/api/minions', json={'title': 'sample app', 'backend': 'codex'}).json()
        mid = minion['id']
        result = client.post(f'/api/minions/{mid}/chat', json={**payload, 'request_id': 'r3'}).json()
        assert result['reply']['actor'] == 'Minion@node-a'
        assert Session.calls[-1].kwargs['tools'] == []
        assert Session.calls[-1].kwargs['backend'] == 'codex'
        assert client.get('/api/minions?query=remember').json()['minions'][0]['id'] == mid
        for invalid in ['Butler:c1', 'ses_desktop_thread', 'task-1:run:1']:
            assert client.post(f'/api/minions/{invalid}/chat', json=payload).status_code == 409
        assert client.post('/api/minions', json={'title': 'bad', 'directory': '../escape'}).status_code == 409
    with TestClient(create_app(config, session_factory=Session)) as client:
        assert len(client.get(f'/api/minions/{mid}').json()['events']) == 2
        result = client.post(f'/api/minions/{mid}/chat', json={**payload, 'request_id': 'r4', 'text': 'continue'}).json()
        assert result['reply']['text'].endswith('True')
        assert len(result['events']) == 4


@pytest.mark.asyncio
async def test_ego_tool_never_uses_task_or_unmanaged_thread_registry(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = DirectRuntime(config, journal, session_factory=Session)
    try:
        journal.set('thread:Butler:secret', 'off-limits')
        assert await runtime.tool('wm_minions', {'operation': 'search', 'query': ''}) == []
        with pytest.raises(ValueError, match='only its owned'):
            await runtime.tool('wm_tasks', {'operation': 'list'})
        created = await runtime.tool('wm_minions', {'operation': 'create', 'title': 'new work', 'text': 'remember this'})
        assert created['result']['reply']['actor'] == 'Minion@node-a'
        await runtime.tool('wm_minions', {'operation': 'append', 'minion_id': created['id'], 'text': 'continue'})
        assert len((await runtime.tool('wm_minions', {'operation': 'get', 'minion_id': created['id']}))['events']) == 4
    finally:
        await runtime.close()
        journal.close()


def test_minion_runtime_can_be_chosen_before_first_turn_and_restores_in_history(tmp_path):
    config = config_for(tmp_path)
    with TestClient(create_app(config, session_factory=Session)) as client:
        value = client.post('/api/minions', json={'title': 'Choose before start'}).json()
        mid = value['id']
        payload = dict(request_id='r1', conversation_id=mid, text='Start', backend='codex')
        assert client.post(f'/api/minions/{mid}/chat', json=payload).status_code == 200
        assert client.get(f'/api/minions/{mid}').json()['backend'] == 'codex'
        assert client.post(f'/api/minions/{mid}/chat', json={**payload, 'request_id': 'r2', 'backend': None}).status_code == 200
        assert client.post(f'/api/minions/{mid}/chat', json={**payload, 'request_id': 'r3', 'backend': 'opencode'}).status_code == 409
        ego = dict(request_id='e1', conversation_id='ego1', text='Start', backend='codex')
        assert client.post('/api/ego/chat', json=ego).status_code == 200
        assert client.get('/api/ego/chat/ego1').json()['backend'] == 'codex'


@pytest.mark.asyncio
async def test_ego_create_cannot_publish_an_unstarted_minion_without_its_task(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = DirectRuntime(config, journal, session_factory=Session)
    try:
        with pytest.raises(ValueError, match='complete initial task'):
            await runtime.tool('wm_minions', {'operation': 'create', 'title': 'Missing task'})
        assert runtime.minions() == []
        created = await runtime.tool('wm_minions', {'operation': 'create', 'title': 'Started task', 'text': 'remember this'})
        assert created['result']['reply']['text'] == 'Minion: database context=True'
        assert len(runtime.events('minion-' + created['id'])) == 2
    finally:
        await runtime.close()
        journal.close()


@pytest.mark.asyncio
async def test_minion_tool_binds_request_ids_instead_of_reusing_parent_input(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = DirectRuntime(config, journal, session_factory=Session)
    try:
        await runtime.chat('Parent request', 'parent-input', 'ego-conversation')
        created = await runtime.tool('wm_minions', {'operation': 'create', 'title': 'Child',
            'text': 'remember this', 'request_id': 'parent-input'})
        assert created['result']['reply']['text'] == 'Minion: database context=True'
        await runtime.tool('wm_minions', {'operation': 'append', 'minion_id': created['id'],
            'text': 'Continue', 'request_id': 'parent-input'})
        assert len(runtime.events('minion-' + created['id'])) == 4
        assert len(runtime.events('ego-ego-conversation')) == 2
    finally:
        await runtime.close()
        journal.close()


@pytest.mark.asyncio
async def test_ego_charter_and_runtime_use_the_same_persisted_session_directory(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    original = tmp_path / 'original-ego'
    original.mkdir()
    journal.set('thread:ego-chat', 'owned-thread')
    journal.set('thread-directory:ego-chat', {'thread_id': 'owned-thread', 'cwd': str(original)})
    calls = []
    class Capture:
        def __init__(self, config, journal, identity, role, session_key, cwd, callback, **kwargs):
            calls.append((cwd, kwargs['instructions']))
        async def run(self, prompt): return 'OK'
    direct = DirectRuntime(config, journal, session_factory=Capture)
    try:
        result = await direct.chat('Hello', 'request', 'chat')
        assert result['reply']['text'] == 'OK'
        assert calls[0][0] == original
        assert f'Your workspace is {original}.' in calls[0][1]
        assert str(config.workspace) in calls[0][1]
    finally:
        journal.close()
