"""Offline contracts only: no SDK import, Claude executable or provider invocation."""
import asyncio
from dataclasses import dataclass
from types import SimpleNamespace
import uuid

import pytest

from wingman.claude import Claude
from wingman.claude_worker import Worker
from wingman.config import Config, validate_agent_runtimes
from wingman.hosts import Host
from wingman.runtime import Runtime
from wingman.store import Store
from wingman.tools import ToolService


@dataclass
class Result:
    session_id: str
    subtype: str = 'success'
    is_error: bool = False
    permission_denials: object = None
    terminal_reason: str = 'completed'


class NeverMessage:
    pass


def fake_sdk(*, block=False, fail=False, missing_result=False):
    instances = []
    class Client:
        def __init__(self, options):
            self.options = options
            self.aborted = False
            self.released = asyncio.Event()
            self.disconnected = False
            instances.append(self)
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            self.disconnected = True
        async def query(self, stream):
            self.inputs = [message async for message in stream]
        async def receive_response(self):
            if block:
                await self.released.wait()
            if not missing_result:
                yield Result(self.options.get('session_id') or self.options['resume'],
                    is_error=fail, terminal_reason='aborted_tools' if self.aborted else 'completed')
        async def interrupt(self):
            self.aborted = True
            self.released.set()
            # Force the result to arrive before interrupt() returns: exercise the race.
            await asyncio.sleep(0)
    sdk = SimpleNamespace(ClaudeSDKClient=Client, ClaudeAgentOptions=lambda **kw: kw,
        ResultMessage=Result, SystemMessage=NeverMessage, AssistantMessage=NeverMessage,
        StreamEvent=NeverMessage, TextBlock=NeverMessage, HookMatcher=lambda **kw: kw,
        PermissionResultDeny=lambda **kw: kw,
        create_sdk_mcp_server=lambda name, tools: tools,
        tool=lambda *args: lambda handler: handler)
    return sdk, instances


def thread_params(root):
    return {'cwd': str(root / 'sample'), 'name': 'Wingman · sample/BackendCoder/claude-test',
            'model': None, 'effort': None, 'dynamicTools': [], 'developerInstructions': 'Synthetic only'}


async def bind(root, monkeypatch, **sdk_options):
    sdk, instances = fake_sdk(**sdk_options)
    monkeypatch.setattr('wingman.claude_worker.load_sdk', lambda: (sdk, sdk, 'synthetic'))
    events = []
    monkeypatch.setattr('wingman.claude_worker.emit', events.append)
    worker = Worker(root, 'never-executed')
    reply = await worker.rpc('thread/start', thread_params(root))
    return worker, reply['thread']['id'], instances, events


@pytest.mark.asyncio
async def test_default_disabled_cannot_start_and_imports_without_sdk(tmp_path):
    client = Claude(Config(root=tmp_path), None, None, host=Host('mac', str(tmp_path), 1))
    with pytest.raises(RuntimeError, match='disabled'):
        await client.start()
    assert client.proc is None
    remote = Host('worker', str(tmp_path), 1, ssh_target='worker@invalid', launcher='/unused')
    with pytest.raises(ValueError, match='disabled'):
        remote.command('claude')


@pytest.mark.asyncio
async def test_uuid_resume_binding_and_scoped_permissions(tmp_path, monkeypatch):
    worker, tid, instances, events = await bind(tmp_path, monkeypatch)
    assert str(uuid.UUID(tid.removeprefix('claude:'))) == tid.removeprefix('claude:')
    with pytest.raises(ValueError, match='identity'):
        await worker.rpc('turn/start', {'threadId': 'opencode:foreign', 'input': []})
    await worker.rpc('turn/start', {'threadId': tid, 'input': [{'type': 'text', 'text': 'synthetic'}]})
    await asyncio.gather(*list(worker.tasks))
    assert events[-1]['params']['turn']['status'] == 'completed'
    assert instances[0].inputs[0]['message']['content'] == 'synthetic'
    assert instances[0].options['strict_mcp_config'] is True
    assert instances[0].options['setting_sources'] == []
    assert instances[0].options['tools'] == ['Read', 'Write', 'Edit']
    assert instances[0].disconnected
    project = tmp_path / 'sample'
    assert await worker.gate({'tool_name': 'Write', 'tool_input': {'file_path': str(project / 'ok.py')}}, None, None) == {}
    for name, path in [('Bash', 'ok.py'), ('Read', '../outside'), ('Read', '.secret'),
                       ('Write', '.claude/settings.json')]:
        denied = await worker.gate({'tool_name': name, 'tool_input': {'file_path': path}}, None, None)
        assert denied['hookSpecificOutput']['permissionDecision'] == 'deny'
    # Only create an internal link; no outside-workspace traversal even in this test.
    (project / 'link').symlink_to(project, target_is_directory=True)
    assert (await worker.gate({'tool_name': 'Read', 'tool_input': {'file_path': 'link/ok.py'}}, None, None))
    await worker.close()
    resumed = Worker(tmp_path, 'never-executed')
    await resumed.rpc('thread/resume', {**thread_params(tmp_path), 'threadId': tid})
    await resumed.rpc('turn/start', {'threadId': tid, 'input': []})
    await asyncio.gather(*list(resumed.tasks))
    assert instances[-1].options['resume'] == tid.removeprefix('claude:')
    assert 'session_id' not in instances[-1].options
    await resumed.close()
    foreign = Worker(tmp_path, 'never-executed')
    try:
        with pytest.raises(ValueError, match='another agent'):
            await foreign.rpc('thread/resume', {**thread_params(tmp_path), 'name': 'foreign', 'threadId': tid})
    finally:
        await foreign.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['abort', 'failure', 'missing-result'])
async def test_terminal_contract_and_interrupt_drain(tmp_path, monkeypatch, mode):
    worker, tid, instances, events = await bind(tmp_path, monkeypatch,
        block=mode == 'abort', fail=mode == 'failure', missing_result=mode == 'missing-result')
    reply = await worker.rpc('turn/start', {'threadId': tid, 'input': []})
    if mode == 'abort':
        with pytest.raises(ValueError, match='Stale'):
            await worker.rpc('turn/interrupt', {'threadId': tid, 'turnId': 'foreign'})
        await worker.rpc('turn/interrupt', {'threadId': tid, 'turnId': reply['turn']['id']})
    await asyncio.gather(*list(worker.tasks))
    assert events[-1]['params']['turn']['status'] == ('interrupted' if mode == 'abort' else 'failed')
    assert instances[-1].disconnected
    await worker.close()


@pytest.mark.asyncio
async def test_bridge_binds_identity_and_returns_dispatch_result(tmp_path, monkeypatch):
    worker, tid, instances, events = await bind(tmp_path, monkeypatch)
    worker.turn = 'owned-turn'
    handler = worker.bridge_tool({'name': 'wm_status', 'description': 'Synthetic', 'inputSchema': {}})
    task = asyncio.create_task(handler({'project_id': 'sample'}))
    await asyncio.sleep(0)
    request = events[-1]
    assert request['params']['threadId'] == tid
    assert request['params']['turnId'] == 'owned-turn'
    assert request['params']['tool'] == 'wm_status'
    worker.pending[request['id']].set_result({'result': {'success': True,
        'contentItems': [{'text': 'synthetic-result'}]}})
    assert await task == {'content': [{'type': 'text', 'text': 'synthetic-result'}], 'isError': False}
    worker.turn = None
    assert (await handler({}))['isError'] is True
    await worker.close()


@pytest.mark.parametrize('recovery', ['recover', 'recover_host'])
def test_named_preset_immutable_and_unknown_jobs_never_replayed(tmp_path, recovery):
    store = Store(tmp_path)
    try:
        store.set_meta('test_mode', True)
        store.create_project('sample', 'Sample', 'synthetic', 1)
        presets = validate_agent_runtimes({'sample/BackendCoder/claude-test': {'engine': 'claude'}})
        Runtime(Config(root=tmp_path, agent_runtimes=presets), store)
        args = {'project_id': 'sample', 'role': 'BackendCoder', 'instance': 'claude-test'}
        tools = ToolService(store)
        actor = tools.call('spawn', 'sample/TechMaster/1', 'wm_spawn', args)
        assert actor['engine'] == 'claude' and actor['model'] is None
        job = store.enqueue(actor['id'], 'Synthetic work', 'sample')
        with pytest.raises(ValueError, match='immutable'):
            tools.call('change', 'sample/TechMaster/1', 'wm_spawn', {**args, 'engine': 'codex'})
        store.execute("update jobs set state='running',attempts=1 where id=?", (job['id'],))
        getattr(store, recovery)(*(['mac'] if recovery == 'recover_host' else []))
        assert store.one('select state from jobs where id=?', (job['id'],))['state'] == 'failed'
        assert 'outcome unknown' in store.one("select body from jobs where kind='failure'")['body']
        assert store.agent('BackendCoder', 'sample')['engine'] == 'codex'
    finally:
        store.db.close()
