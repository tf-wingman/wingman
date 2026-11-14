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
            assert 'Use wm_cluster to choose' not in params['developerInstructions']
            assert 'wm_cluster is optional' in params['developerInstructions']
            assert 'read-only SSH to configured fleet hosts' in params['developerInstructions']
            assert 'actual attempted operation' in params['developerInstructions']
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
async def test_thread_directory_survives_runtime_directory_change(tmp_path, backend):
    from wingman.agents.opencode import OpenCode
    config = config_for(tmp_path)
    journal = Journal(config.database)
    old = config.files / 'original-coordinator'
    moved = config.files / 'moved-coordinator'
    calls = []
    class ACP(OpenCode):
        async def start(self): pass
        async def run(self, cwd, prior, prompt, instructions, tools, callback, model, effort, save):
            calls.append((cwd, prior, instructions))
            save('owned-session')
            return 'Hello'
        async def close(self): pass
    class CodexTransport(Transport):
        async def rpc(self, method, params):
            if method in {'thread/start', 'thread/resume'}:
                calls.append((params['cwd'], params.get('threadId'), params['developerInstructions']))
            return await super().rpc(method, params)
    async def callback(*args): return {}
    try:
        for cwd in [old, moved]:
            s = AgentSession(config, journal, config.identity('Butler'), 'Butler', 'same-session',
                             cwd, callback, backend=backend, transport=ACP if backend == 'opencode' else CodexTransport)
            await s.run('Hello')
        assert [str(c[0]) for c in calls] == [str(old), str(old)]
        assert calls[1][1] == journal.get('thread:same-session')
        assert f'Your current working directory is {old}.' in calls[1][2]
        assert not moved.exists()
        # A new conversation gets the newly configured directory.
        s = AgentSession(config, journal, config.identity('Butler'), 'Butler', 'new-session',
                         moved, callback, backend=backend, transport=ACP if backend == 'opencode' else CodexTransport)
        await s.run('Hello')
        assert str(calls[-1][0]) == str(moved)
        assert calls[-1][1] is None
    finally:
        journal.close()


def test_stale_thread_binding_never_redirects_another_session(tmp_path):
    from wingman.agents.session import session_directory
    config = config_for(tmp_path)
    journal = Journal(config.database)
    try:
        journal.set('thread:owned', 'new-id')
        journal.set('thread-directory:owned', {'thread_id': 'old-id', 'cwd': str(tmp_path / 'old')})
        assert session_directory(journal, 'owned', config.workspace) == config.workspace
    finally:
        journal.close()


@pytest.mark.asyncio
async def test_missing_bound_directory_is_not_silently_recreated(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    original = tmp_path / 'missing-original'
    journal.set('thread:owned', 'owned-id')
    journal.set('thread-directory:owned', {'thread_id': 'owned-id', 'cwd': str(original)})
    async def callback(*args): return {}
    try:
        s = AgentSession(config, journal, config.identity('Butler'), 'Butler', 'owned',
                         config.butler_workspace, callback, transport=Transport)
        with pytest.raises(ValueError, match='Original session working directory is missing'):
            await s.run('Hello')
        assert not original.exists()
        assert journal.get('thread:owned') == 'owned-id'
    finally:
        journal.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('fails', [False, True])
async def test_opencode_resume_saves_binding_only_after_success_and_never_replaces_history(tmp_path, fails):
    from unittest.mock import AsyncMock
    from wingman.agents.opencode import OpenCode
    config = config_for(tmp_path)
    client = OpenCode(config, AsyncMock(), AsyncMock())
    client.rpc = AsyncMock(side_effect=RuntimeError('session belongs to another cwd') if fails else
                           [{}, {}, {}, {'stopReason': 'end_turn'}])
    saved = []
    try:
        args = (config.butler_workspace, 'existing-id', 'Hello', 'Instructions', [], AsyncMock(),
                'test-model', 'high', saved.append)
        if fails:
            with pytest.raises(RuntimeError, match='another cwd'):
                await client.run(*args)
            assert saved == []
        else:
            await client.run(*args)
            assert saved == ['existing-id']
        methods = [c.args[0] for c in client.rpc.call_args_list]
        assert methods[0] == 'session/resume'
        assert 'session/new' not in methods
    finally:
        await client.close()
