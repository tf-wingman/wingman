"""Exercise composition through public APIs and a provider-neutral execution seam."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from support import config_for
from wingman.application.session import AgentSession
from wingman.api.app import create_app
from wingman.application.composition import export_library
from wingman.capabilities.resolve import Capabilities
from wingman.memory.store import Memory
from wingman.persistence.journal import Journal
from wingman.runtimes import RUNTIMES


def change(directory, file, mutate):
    path = directory/file
    value = json.loads(path.read_text())
    mutate(value)
    path.write_text(json.dumps(value))


@pytest.fixture
def library(tmp_path):
    return export_library(tmp_path/'library')


class Engine:
    runs = []
    action = None

    def __init__(self, settings, on_step, callback):
        self.settings, self.on_step, self.callback = settings, on_step, callback

    async def start(self):
        pass

    async def run(self, cwd, prior, prompt, instructions, tools, callback, model, effort, save):
        type(self).runs.append(dict(cwd=cwd, prior=prior, prompt=prompt, instructions=instructions,
                                   tools=[tool['name'] for tool in tools], model=model, settings=self.settings))
        save(prior or 'owned-session')
        await self.on_step({'type': 'toolCall', 'id': 'one'})
        if type(self).action:
            return await type(self).action(callback)
        return 'Completed with evidence'

    async def close(self):
        pass


@pytest.fixture
def engines(monkeypatch):
    class Codex(Engine):
        runs = []
    class OpenCode(Engine):
        runs = []
    monkeypatch.setitem(RUNTIMES, 'codex', Codex)
    monkeypatch.setitem(RUNTIMES, 'opencode', OpenCode)
    return Codex, OpenCode


def test_custom_lineup_template_soul_and_runtime_through_public_api(tmp_path, library, engines):
    (library/'analyst.md').write_text('Reconcile the supplied records and cite discrepancies.')
    (library/'soul.md').write_text('Be curious and precise. Preserve literal {braces}.')
    def customize(data):
        data['templates']['analysis'] = dict(role='Financial reviewer', instructions='analyst.md', soul='soul.md')
        data['agents']['Auditor'] = {**data['agents']['Worker'], 'template': 'analysis',
                                     'runtime': 'codex-worker', 'capabilities': [], 'memories': []}
        data['agents']['Companion'] = data['agents'].pop('Lead')
        data['lead'] = 'Companion'
    change(library, 'agents.json', customize)
    config = config_for(tmp_path/'node', library=library)
    with TestClient(create_app(config)) as client:
        catalog = client.get('/api/agents').json()
        assert catalog['lineup']['lead'] == 'Companion'
        assert next(a for a in catalog['agents'] if a['id'] == 'Auditor')['role'] == 'Financial reviewer'
        result = client.post('/api/chat', json=dict(agent='Auditor', request_id='r1', conversation_id='c1', text='Review'))
        assert result.status_code == 200 and not result.json()['reply']['error'], result.text
        assert result.json()['reply']['actor'] == 'Auditor@node-a'
        run = engines[0].runs[-1]
        assert 'Reconcile the supplied records' in run['instructions']
        assert 'Preserve literal {braces}' in run['instructions']
        assert run['tools'] == []
        assert client.get('/api/chat/c1?agent=Auditor').json()['events']
        assert client.get('/api/chat/c1?agent=Wingman').json()['events'] == []
        assert engines[1].runs == []


def test_commander_selection_changes_new_conversations_not_owned_threads(tmp_path, engines):
    config = config_for(tmp_path)
    with TestClient(create_app(config)) as client:
        payload = dict(agent='Lead', request_id='r1', conversation_id='c1', text='First')
        assert not client.post('/api/chat', json=payload).json()['reply']['error']
        selection = dict(runtime='codex-worker', capabilities=['memory'], memories=['personal'])
        assert client.post('/api/agents/Lead/selection', json=selection).status_code == 200
        assert not client.post('/api/chat', json={**payload, 'request_id': 'r2', 'text': 'Continue'}).json()['reply']['error']
        assert len(engines[1].runs) == 2
        assert not client.post('/api/chat', json={**payload, 'request_id': 'r3', 'conversation_id': 'c2'}).json()['reply']['error']
        assert engines[0].runs[-1]['tools'] == ['wm_memory']
        assert client.post('/api/agents/Lead/selection', json={'capabilities': ['formation']}).status_code == 409
        assert client.post('/api/agents/Lead/selection', json={'runtime': '../outside'}).status_code == 409
        assert client.post('/api/chat', json={**payload, 'request_id': 'r4', 'runtime': 'codex-worker'}).status_code == 409


def test_owned_worker_keeps_conversation_after_self_selecting_another_runtime(tmp_path, engines):
    async def select(call):
        await call('wm_configure', dict(operation='select', runtime='codex-worker'))
        return 'Selected defaults'
    engines[1].action = staticmethod(select)
    with TestClient(create_app(config_for(tmp_path))) as client:
        worker = client.post('/api/workers', json={'title': 'Owned'}).json()
        path = f'/api/workers/{worker["id"]}/chat'
        payload = dict(request_id='first', conversation_id='owned', text='Choose your next engine')
        assert not client.post(path, json=payload).json()['reply']['error']
        assert not client.post(path, json={**payload, 'request_id': 'next'}).json()['reply']['error']
        assert len(engines[1].runs) == 2 and not engines[0].runs


def test_invalid_direct_capabilities_fail_catalog_validation(tmp_path, library):
    change(library, 'agents.json', lambda d: d['agents']['Worker'].update(direct_capabilities=['unknown']))
    with pytest.raises(ValueError, match='exceeds'):
        config_for(tmp_path/'node', library=library)


@pytest.mark.asyncio
async def test_agent_can_select_only_granted_components(tmp_path, engines):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    async def action(call):
        with pytest.raises(ValueError, match='exceeds'):
            await call('wm_configure', dict(operation='select', capabilities=['formation']))
        with pytest.raises(ValueError, match='unavailable'):
            await call('wm_tasks', dict(operation='list'))
        result = await call('wm_configure', dict(operation='select', runtime='codex-worker',
                           capabilities=['memory'], memories=['personal']))
        assert result['selection']['runtime'] == 'codex-worker'
        return 'Selected next conversation'
    engines[1].action = staticmethod(action)
    async def unavailable(*_):
        raise AssertionError('No application tool should be called')
    try:
        session = AgentSession(config, journal, 'Lead@node-a', 'Lead', 'self-selection',
                               config.files/'Lead', unavailable, direct=True)
        assert await session.run('Choose your components') == 'Selected next conversation'
        assert journal.get('agent-selection:Lead')['runtime'] == 'codex-worker'
        assert session.policy.backend == 'opencode'
        snapshots = [json.loads(row[0]) for row in journal.db.execute("select value from metadata where key like 'run:%'")]
        assert snapshots[0]['status'] == 'completed'
        assert snapshots[0]['policy']['runtime'] == 'opencode-worker'
    finally:
        journal.close()


@pytest.mark.asyncio
async def test_memory_is_sourced_scoped_and_portable_across_runtimes(tmp_path, engines):
    config = config_for(tmp_path)
    memory = Memory(config.memory_database)
    memory.remember('personal', 'Lead@node-a', 'Use the reconciliation checklist.', 'Commander request', 'Commander', verified=True)
    memory.remember('personal', 'SomeoneElse@node-a', 'Private unrelated information', 'Private source', 'Commander')
    journal = Journal(config.database)
    async def action(call):
        found = await call('wm_memory', dict(operation='search', collection='personal', query='checklist'))
        assert len(found) == 1
        with pytest.raises(ValueError, match='not selected'):
            await call('wm_memory', dict(operation='search', collection='organization'))
        item = await call('wm_memory', dict(operation='remember', collection='personal',
                         text='Reconciliation completed', source='run evidence', kind='experience'))
        assert item['verified'] is False
        return 'Remembered'
    engines[1].action = staticmethod(action)
    async def unavailable(*_):
        raise AssertionError('Unexpected application callback')
    try:
        first = AgentSession(config, journal, 'Lead@node-a', 'Lead', 'first', config.files/'Lead', unavailable, direct=True)
        assert await first.run('Review') == 'Remembered'
        second = AgentSession(config, journal, 'Lead@node-a', 'Lead', 'second', config.files/'Lead', unavailable,
                              runtime='codex-worker', direct=True)
        await second.run('Continue with another engine')
        context = engines[0].runs[-1]['instructions']
        assert 'Reconciliation completed' in context
        assert 'Private unrelated information' not in context
        with pytest.raises(ValueError, match='project-bound'):
            config.components.memory.collections['project'].owner('Lead@node-a')
    finally:
        journal.close()


def test_bad_catalog_reference_fails_before_runtime_storage(tmp_path, library):
    change(library, 'agents.json', lambda d: d['agents']['Lead']['allow']['runtimes'].append('unknown'))
    with pytest.raises(ValueError, match='unknown component'):
        config_for(tmp_path/'node', library=library)
    assert not (tmp_path/'node/db').exists()


@pytest.mark.asyncio
async def test_selected_skills_and_http_mcp_are_bound_and_cleaned_up(tmp_path, library, monkeypatch):
    (library/'checklist.md').write_text('Check every cited record against the source.')
    change(library, 'capabilities.json', lambda d: d.update(
        skills={'checklist': 'checklist.md'}, mcp={'records': {'url': 'http://records/mcp',
            'headers_env': {'Authorization': 'RECORDS_AUTH'}}},
        bundles={**d['bundles'], 'research': {'skills': ['checklist'], 'mcp': ['records']}}))
    config = config_for(tmp_path/'node', library=library)
    requests, clients = [], []
    async def server(request):
        assert request.headers['Authorization'] == 'Bearer private-token'
        requests.append(request.method)
        if request.method == 'DELETE':
            return httpx.Response(204)
        data = json.loads(request.content)
        if data['method'] == 'notifications/initialized':
            return httpx.Response(202)
        if data['method'] == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif data['method'] == 'tools/list':
            result = {'tools': [{'name': 'lookup', 'description': 'Look up a record', 'inputSchema': {'type': 'object'}}]}
        else:
            assert data['params']['name'] == 'lookup'
            result = {'content': [{'type': 'text', 'text': 'record found'}]}
        return httpx.Response(200, headers={'Mcp-Session-Id': 'owned-session'},
                              json={'jsonrpc': '2.0', 'id': data['id'], 'result': result})
    original = httpx.AsyncClient
    def client(**kwargs):
        value = original(transport=httpx.MockTransport(server), **kwargs)
        clients.append(value)
        return value
    monkeypatch.setenv('RECORDS_AUTH', 'Bearer private-token')
    monkeypatch.setattr('wingman.capabilities.resolve.httpx.AsyncClient', client)
    async def no_builtin(*_):
        raise AssertionError('External tool must not enter the builtin callback')
    async with Capabilities(config.components.capabilities, library, ['research'], no_builtin) as capabilities:
        assert len(capabilities.skills) == 1 and 'every cited record' in capabilities.skills[0]
        assert [t['name'] for t in capabilities.tools] == ['mcp_records_lookup']
        result = await capabilities.call('mcp_records_lookup', {'id': 'one'})
        assert result['content'][0]['text'] == 'record found'
        with pytest.raises(ValueError, match='unavailable'):
            await capabilities.call('wm_tasks', {})
    assert all(client.is_closed for client in clients)
    assert requests[-1] == 'DELETE'
