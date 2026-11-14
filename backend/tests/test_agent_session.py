import json

import httpx
import pytest

from wingman.agents.session import AgentSession
from wingman.persistence.journal import Journal
from wingman.config import NodeConfig
from support import config_for
from wingman.clients.tasks import TaskClient


class Transport:
    calls = []
    def __init__(self, config, event, request):
        self.event, self.request = event, request
    async def start(self):
        pass
    async def rpc(self, method, params):
        self.calls.append((method, params))
        if method in {'thread/start', 'thread/resume'}:
            return {'thread': {'id': 'durable-thread'}}
        await self.event({'method': 'item/completed', 'params': {'item': {'type': 'agentMessage', 'text': 'Hello', 'phase': 'final_answer'}}})
        await self.event({'method': 'turn/completed', 'params': {'turn': {'id': 'turn-1', 'status': 'completed'}}})
        return {'turn': {'id': 'turn-1'}}
    async def close(self):
        pass


@pytest.mark.asyncio
async def test_session_resumes_owned_local_thread_and_returns_final_text(tmp_path):
    config = config_for(tmp_path, workspace=tmp_path / 'work')
    journal = Journal(config.database)
    async def callback(name, arguments):
        return {'actor': 'Butler@node-a'}
    try:
        Transport.calls = []
        for _ in range(2):
            session = AgentSession(config, journal, config.identity('Butler'), 'Butler', 'conversation-1',
                                   config.butler_workspace, callback, transport=Transport)
            assert await session.run('Hello') == 'Hello'
            method, params = Transport.calls[-2]
            assert params['cwd'] == str(config.butler_workspace)
            assert f'The configured project root on this host is {config.workspace}.' in params['developerInstructions']
            assert f'Your current working directory is {config.butler_workspace}.' in params['developerInstructions']
        assert Transport.calls[-2][0] == 'thread/resume'
        assert journal.get('thread:conversation-1') == 'durable-thread'
        response = await session.request({'method': 'item/tool/call', 'params': {'tool': 'wm_cluster', 'arguments': '{}'}})
        assert json.loads(response['contentItems'][0]['text'])['actor'] == 'Butler@node-a'
    finally:
        journal.close()


@pytest.mark.asyncio
async def test_opencode_gets_project_root_on_new_and_resumed_butler_turns(tmp_path):
    from wingman.agents.opencode import OpenCode
    config = config_for(tmp_path)
    journal = Journal(config.database)
    calls = []
    class Runtime(OpenCode):
        async def start(self):
            pass
        async def run(self, cwd, prior, prompt, instructions, tools, callback, model, effort, save):
            calls.append((cwd, prior, instructions))
            save('owned-session')
            return 'Located project'
        async def close(self):
            pass
    async def callback(*args):
        raise AssertionError('No tool call expected')
    try:
        for _ in range(2):
            session = AgentSession(config, journal, config.identity('Butler'), 'Butler', 'discovery',
                                   config.butler_workspace, callback, transport=Runtime)
            assert await session.run('Find the existing project') == 'Located project'
        assert [c[1] for c in calls] == [None, 'owned-session']
        for cwd, _, instructions in calls:
            assert cwd == config.butler_workspace
            assert f'The configured project root on this host is {config.workspace}.' in instructions
            assert 'inspect the configured project root' in instructions
    finally:
        journal.close()


@pytest.mark.asyncio
async def test_task_client_retries_only_version_conflicts():
    patches = []
    async def handle(request):
        if request.url.path == '/health':
            return httpx.Response(200, headers={'Wingman-Tasks-API': '1'}, json={'service': 'wingman-tasks', 'api_version': 1})
        if request.method == 'GET':
            return httpx.Response(200, headers={'Wingman-Tasks-API': '1'}, json={'version': len(patches) + 1})
        patches.append(json.loads(request.content))
        if len(patches) == 1:
            return httpx.Response(409, headers={'Wingman-Tasks-API': '1'}, json={'detail': 'Stale version; current version is 2'})
        return httpx.Response(200, headers={'Wingman-Tasks-API': '1'}, json={'status': 'in_progress'})
    client = TaskClient('http://service', httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    try:
        await client.update('task-1', 'Worker@node-a', {'progress': 'Tested'}, 'lease-token')
        assert [payload['expected_version'] for payload in patches] == [1, 2]
        assert all(payload['actor'] == 'Worker@node-a' and payload['token'] == 'lease-token' for payload in patches)
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('backend', ['codex', 'opencode'])
async def test_runtime_facts_use_bound_policy_and_refresh_for_resumed_direct_sessions(tmp_path, monkeypatch, backend):
    from wingman.agents.opencode import OpenCode
    config = config_for(tmp_path)
    journal = Journal(config.database)
    calls = []
    specs = {'os': 'TestOS', 'architecture': 'test', 'cpu_count': 8, 'memory_bytes': 123, 'disk_free_bytes': 456}
    monkeypatch.setattr('wingman.agents.session.hardware', lambda path: dict(specs))
    class ACP(OpenCode):
        async def start(self): pass
        async def run(self, cwd, prior, prompt, instructions, tools, callback, model, effort, save):
            calls.append(instructions);save('owned-session');return 'Reported facts'
        async def close(self): pass
    class CodexTransport(Transport):
        async def rpc(self, method, params):
            if method in {'thread/start', 'thread/resume'}:
                calls.append(params['developerInstructions'])
            return await super().rpc(method, params)
    async def callback(*args):
        raise AssertionError('No agent tools needed to report its own runtime facts')
    journal.set('session-policy:ego-test', {'backend': backend, 'model': 'persisted-custom-model', 'effort': 'low'})
    try:
        for disk in [456, 789]:
            specs['disk_free_bytes'] = disk
            session = AgentSession(config, journal, config.identity('Ego'), 'Ego', 'ego-test',
                config.files / 'ego', callback, instructions='Direct Ego isolation instructions', tools=[],
                transport=ACP if backend == 'opencode' else CodexTransport)
            await session.run('Report your model, effort and specs')
            assert calls[-1].startswith('Direct Ego isolation instructions')
            facts = json.loads(calls[-1].split('Current runtime facts supplied by Wingman for this turn:\n')[1].splitlines()[0])
            assert facts == {'identity': 'Ego@node-a', 'host_name': 'node-a', 'backend': backend,
                'model': 'persisted-custom-model', 'reasoning_effort': 'low', 'agent_capacity': config.capacity,
                'machine_specs': specs}
        assert len(calls) == 2
    finally:
        journal.close()
