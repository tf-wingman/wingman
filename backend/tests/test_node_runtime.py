import asyncio
from copy import deepcopy
import time

import httpx
import pytest

from wingman.application.runtime import NodeRuntime, Unavailable
from wingman.clients.tasks import TaskServiceError
from test_cluster import Network


class Tasks:
    def __init__(self):
        self.value = {'id': 'task-1', 'project_id': 'demo', 'status': 'todo', 'role': 'Worker',
                      'assignee': 'Worker@node-0', 'version': 1, 'lease_generation': 0}
        self.calls = []
        self.fail_renew = False
    async def task(self, identifier):
        await asyncio.sleep(0)
        return deepcopy(self.value)
    async def request(self, method, path, data=None, params=None):
        self.calls.append((method, path, data))
        if path.endswith('/claim'):
            self.value.update(status='in_progress', lease={'token': 'fence'}, lease_generation=1)
            return deepcopy(self.value)
        if path.endswith('/renew') and self.fail_renew:
            raise TaskServiceError(409, 'Lease is expired or fenced')
        return {'id': 'demo', 'objective': 'Build a page'}
    async def update(self, identifier, actor, data, token=None):
        self.calls.append(('UPDATE', identifier, {'actor': actor, 'token': token, **data}))
        self.value.update(data)
        return deepcopy(self.value)
    async def close(self):
        pass


class Session:
    instances = []
    def __init__(self, config, journal, identity, role, session_key, cwd, callback, on_step=None, **kwargs):
        self.identity, self.callback, self.role = identity, callback, role
        self.canceled = False
        self.instances.append(self)
    async def run(self, prompt):
        if self.role == 'Wingman':
            return 'Response from the leader'
        try:
            await asyncio.Event().wait()
        finally:
            self.canceled = True


@pytest.mark.asyncio
async def test_chat_routes_to_leader_and_retries_do_not_repeat_a_turn(tmp_path):
    network = Network(tmp_path, count=2)
    tasks = Tasks()
    runtimes = {}
    try:
        await network.settle()
        for name, node in network.nodes.items():
            runtimes[name] = NodeRuntime(node.config, node.journal, node, tasks=tasks, session_factory=Session)
        async def handle(request):
            import json
            target = runtimes[request.url.host]
            payload = json.loads(request.content)
            for event in payload['history']:
                target.journal.append(event)
            return httpx.Response(200, json=await target.answer(payload['event']))
        follower = runtimes['node-1']
        await follower.http.aclose()
        follower.http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        event = {'id': 'human-message-1', 'request_id': 'request-1', 'conversation_id': 'conversation-1',
                 'role': 'user', 'actor': 'Human@node-1', 'at': time.time(), 'text': 'Hello'}
        before = len(Session.instances)
        first = await follower.chat(event)
        second = await follower.chat(event)
        assert first['reply'] == second['reply']
        assert first['reply']['actor'] == 'Wingman@node-0'
        assert len(Session.instances) == before + 1
        assert len(follower.journal.events('conversation-1')) == 2
        network.now += 20
        with pytest.raises(Unavailable):
            await follower.chat({**event, 'id': 'another', 'request_id': 'another'})
    finally:
        for runtime in runtimes.values():
            await runtime.close()
        await network.close()


@pytest.mark.asyncio
async def test_execution_is_local_deduplicated_and_stops_on_lease_failure(tmp_path):
    network = Network(tmp_path, count=1)
    await network.settle()
    node = network.nodes['node-0']
    tasks = Tasks()
    tasks.fail_renew = True
    runtime = NodeRuntime(node.config, node.journal, node, tasks=tasks, session_factory=Session, renew_seconds=.001)
    try:
        request = {'leader_id': node.config.node_id, 'term': node.term, 'view': node.view,
                   'task_id': 'task-1', 'agent_name': 'Worker', 'mode': 'run'}
        before = len(Session.instances)
        responses = await asyncio.gather(runtime.execute(request), runtime.execute(request))
        assert {response['status'] for response in responses} == {'accepted', 'running'}
        future = runtime.active['task-1']['task']
        await asyncio.wait_for(future, 2)
        assert len(Session.instances) == before + 1
        assert Session.instances[-1].canceled
        assert not runtime.active
        assert tasks.value['status'] == 'blocked'
        assert all(call[2]['actor'] == 'Worker@node-0' for call in tasks.calls if call[0] == 'UPDATE')
        assert node.journal.get('execution:task-1')['status'] == 'failed'
        with pytest.raises(Unavailable):
            await runtime.execute({**request, 'term': node.term - 1})
    finally:
        await runtime.close()
        await network.close()


@pytest.mark.asyncio
async def test_tool_binds_actor_and_fence_token(tmp_path):
    network = Network(tmp_path, count=1)
    await network.settle()
    node = network.nodes['node-0']
    tasks = Tasks()
    runtime = NodeRuntime(node.config, node.journal, node, tasks=tasks)
    try:
        await runtime.tool('Worker@node-0', 'wm_tasks', {'operation': 'update', 'task_id': 'task-1',
            'data': {'progress': 'Implemented'}}, 'task-1', 'fence')
        assert tasks.calls[-1][2] == {'actor': 'Worker@node-0', 'token': 'fence', 'progress': 'Implemented'}
        with pytest.raises(ValueError, match='bound by Wingman'):
            await runtime.tool('Worker@node-0', 'wm_tasks', {'operation': 'create', 'data': {'actor': 'Fake@node-0'}})
    finally:
        await runtime.close()
        await network.close()


@pytest.mark.asyncio
async def test_scheduler_routes_review_to_designated_remote_identity(tmp_path):
    from unittest.mock import AsyncMock
    network = Network(tmp_path, count=2)
    await network.settle()
    node = network.nodes['node-0']
    tasks = Tasks()
    tasks.value.update(status='review', assignee='Worker@node-1', submitted_by='Worker@node-1',
                       reviewer='TechnicalManager@node-0')
    tasks.tasks = AsyncMock(return_value=[deepcopy(tasks.value)])
    runtime = NodeRuntime(node.config, node.journal, node, tasks=tasks)
    runtime.dispatch = AsyncMock()
    try:
        await runtime.schedule_once()
        runtime.dispatch.assert_awaited_once_with('task-1', 'node-0', 'TechnicalManager', 'Wingman@node-0', mode='review')
        request = {'leader_id': node.config.node_id, 'term': node.term, 'view': node.view,
                   'task_id': 'task-1', 'agent_name': 'ProductManager', 'mode': 'review'}
        with pytest.raises(ValueError, match='different agent'):
            await runtime.execute(request)
    finally:
        await runtime.close()
        await network.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('assignee', ['human', None])
async def test_review_accepts_human_or_unassigned_task_without_host_identity(tmp_path, assignee):
    class Reviewer(Session):
        async def run(self, prompt):
            assert 'Review this task independently' in prompt
            return 'Reviewed the supplied artifacts'
    network = Network(tmp_path, count=1)
    await network.settle()
    node = network.nodes['node-0']
    tasks = Tasks()
    tasks.value.update(status='review', assignee=assignee, submitted_by='human', reviewer='TechnicalManager@node-0')
    runtime = NodeRuntime(node.config, node.journal, node, tasks=tasks, session_factory=Reviewer)
    try:
        request = {'leader_id': node.config.node_id, 'term': node.term, 'view': node.view,
                   'task_id': 'task-1', 'agent_name': 'TechnicalManager', 'mode': 'review'}
        await runtime.execute(request)
        await runtime.active['task-1']['task']
        assert node.journal.get('execution:task-1')['status'] == 'finished'
    finally:
        await runtime.close()
        await network.close()


@pytest.mark.asyncio
async def test_shared_documents_bind_actor_and_versions_and_reject_project_file_substitutes(tmp_path):
    from unittest.mock import AsyncMock
    network = Network(tmp_path, count=1)
    await network.settle()
    node = network.nodes['node-0']
    tasks = Tasks()
    tasks.request = AsyncMock(return_value={'id': 'shared', 'version': 4, 'project_id': None})
    runtime = NodeRuntime(node.config, node.journal, node, tasks=tasks)
    try:
        await runtime.tool('Wingman@node-0', 'wm_documents', {'operation': 'update', 'document_id': 'shared', 'data': {'body': 'New note'}})
        assert tasks.request.call_args.args == ('PATCH', '/api/documents/shared',
            {'body': 'New note', 'actor': 'Wingman@node-0', 'expected_version': 4})
        with pytest.raises(ValueError, match='project repository'):
            await runtime.tool('Worker@node-0', 'wm_documents', {'operation': 'create', 'data': {'project_id': 'demo'}})
        tasks.upload = AsyncMock(return_value={'id': 'file-1'})
        node.config.coordinator_workspace.mkdir(parents=True)
        (node.config.coordinator_workspace / 'shared.txt').write_text('Shared')
        assert await runtime.tool('Wingman@node-0', 'wm_files', {'operation': 'upload', 'path': 'shared.txt'}) == {'id': 'file-1'}
        for path in ['../outside', str(tmp_path / 'outside')]:
            with pytest.raises(ValueError, match='relative'):
                await runtime.tool('Wingman@node-0', 'wm_files', {'operation': 'upload', 'path': path})
    finally:
        await runtime.close()
        await network.close()


@pytest.mark.asyncio
async def test_cluster_lookup_defaults_to_names_with_optional_coordination_details(tmp_path):
    network = Network(tmp_path, count=2)
    runtime = None
    try:
        await network.settle()
        node = network.nodes['node-0']
        runtime = NodeRuntime(node.config, node.journal, node, tasks=Tasks(), session_factory=Session)
        assert await runtime.tool('Wingman@node-0', 'wm_cluster', {}) == {'nodes': ['node-0', 'node-1']}
        assert await runtime.tool('Worker@node-0', 'wm_cluster', {'details': False}) == {'nodes': ['node-0', 'node-1']}
        assert await runtime.tool('Worker@node-0', 'wm_cluster', {'details': True}) == node.status()
        # The scheduler still has the complete execution-node data without using this tool.
        assert runtime.nodes()['node-1']['url'] == network.nodes['node-1'].config.advertise_url
        assert 'capacity' in runtime.nodes()['node-1']
    finally:
        if runtime: await runtime.close()
        await network.close()


@pytest.mark.asyncio
async def test_project_manager_dispatches_as_a_separate_task_role(tmp_path):
    network = Network(tmp_path, count=1)
    await network.settle()
    node = network.nodes['node-0']
    tasks = Tasks()
    tasks.value.update(role='ProjectManager', assignee='ProjectManager@node-0')
    runtime = NodeRuntime(node.config, node.journal, node, tasks=tasks, session_factory=Session)
    try:
        result = await runtime.dispatch('task-1', 'node-0', 'ProjectManager', 'Wingman@node-0')
        assert result['actor'] == 'ProjectManager@node-0'
        await asyncio.sleep(.01)
        assert Session.instances[-1].role == 'ProjectManager'
        for removed in ['Seeker', 'Hunter', 'Minion', 'Ego']:
            with pytest.raises(ValueError, match='Unknown agent role'):
                await runtime.dispatch('task-1', 'node-0', removed, 'Wingman@node-0')
    finally:
        await runtime.close()
        await network.close()
