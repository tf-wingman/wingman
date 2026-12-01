"""Leader chat routing and local execution; task state is always remote."""
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import time
import uuid

import httpx

from wingman.application.session import AgentSession
from wingman.application.policy import bind_policy, policy
from wingman.clients.tasks import TaskClient, TaskServiceError, key


class Unavailable(RuntimeError):
    pass


class NodeRuntime:
    def __init__(self, config, journal, cluster, tasks=None, session_factory=AgentSession, renew_seconds=20):
        self.config, self.journal, self.cluster = config, journal, cluster
        self.tasks = tasks or TaskClient(config.task_url)
        self.session_factory = session_factory
        self.renew_seconds = renew_seconds
        self.http = httpx.AsyncClient(timeout=15, trust_env=False)
        self.active = {}
        self.chat_locks = {}
        self.error = None
        self.tasks_online = False

    def nodes(self):
        return {node['node_id']: node for node in self.cluster.status()['nodes']}

    def leader(self):
        leader = self.cluster.leader_id
        if not leader or leader not in self.nodes():
            raise Unavailable('A leader is being elected; retry shortly')
        return self.nodes()[leader]

    async def remote(self, node, path, data, timeout=15):
        response = await self.http.post(node['url'] + path, json=data, timeout=timeout)
        if response.is_error:
            raise Unavailable(str(response.json().get('detail', response.reason_phrase)))
        return response.json()

    async def tool(self, identity, name, arguments, owned_task=None, token=None):
        data = dict(arguments.get('data') or {})
        if any(field in data for field in ['actor', 'expected_version', 'token']):
            raise ValueError('Actor, versions and lease tokens are bound by Wingman')
        if identity == self.config.identity(self.config.components.agents.coordinator) and not self.cluster.is_leader:
            raise Unavailable('Wingman leadership changed; retry through the elected leader')
        if name == 'wm_cluster':
            if arguments.get('details') is True:
                return self.cluster.status()
            return {'nodes': sorted(self.nodes())}
        operation = arguments.get('operation')
        if name == 'wm_projects':
            if operation == 'list':
                return await self.tasks.request('GET', '/api/projects')
            if operation == 'get':
                return await self.tasks.request('GET', '/api/projects/' + key(arguments['project_id']))
            if operation == 'create':
                return await self.tasks.request('POST', '/api/projects', {**data, 'actor': identity})
        if name == 'wm_tasks':
            identifier = arguments.get('task_id')
            if operation == 'schema':
                return await self.tasks.request('GET', '/api/schema/tasks')
            if operation == 'list':
                return await self.tasks.tasks(**data)
            if operation == 'get':
                return await self.tasks.task(identifier)
            if operation == 'create':
                return await self.tasks.request('POST', '/api/tasks', {**data, 'actor': identity})
            if operation == 'update':
                return await self.tasks.update(identifier, identity, data, token if identifier == owned_task else None)
            if operation == 'recover':
                value = await self.tasks.task(identifier)
                return await self.tasks.request('POST', '/api/tasks/' + key(identifier) + '/recover',
                    {**data, 'actor': identity, 'expected_version': value['version']})
        if name == 'wm_documents':
            identifier = arguments.get('document_id')
            if operation == 'list':
                return await self.tasks.request('GET', '/api/documents')
            if operation == 'get':
                return await self.tasks.request('GET', '/api/documents/' + key(identifier))
            if data.get('project_id'):
                raise ValueError('Project specifications and notes belong in the project repository')
            if operation == 'create':
                return await self.tasks.request('POST', '/api/documents', {**data, 'actor': identity})
            if operation == 'update':
                value = await self.tasks.request('GET', '/api/documents/' + key(identifier))
                if value.get('project_id'):
                    raise ValueError('Project specifications and notes belong in the project repository')
                return await self.tasks.request('PATCH', '/api/documents/' + key(identifier),
                    {**data, 'actor': identity, 'expected_version': value['version']})
        if name == 'wm_files':
            if operation == 'list':
                params = {'document_id': arguments['document_id']} if arguments.get('document_id') else None
                return await self.tasks.request('GET', '/api/files', params=params)
            if operation == 'get':
                identifier = arguments['file_id']
                value = await self.tasks.request('GET', '/api/files/' + key(identifier))
                return {**value, 'download_url': self.config.task_url + '/api/files/' + key(identifier) + '/content'}
            if operation == 'upload':
                base = self.config.coordinator_workspace
                if owned_task:
                    task = await self.tasks.task(owned_task)
                    base = self.config.workspace / task['project_id']
                relative = Path(arguments['path'])
                if relative.is_absolute() or '..' in relative.parts:
                    raise ValueError('Upload path must be relative to the agent workspace')
                path = base / relative
                excluded = [Path(p).expanduser() for p in self.config.excluded_paths]
                if any(path == p or p in path.parents for p in excluded):
                    raise ValueError('Upload path is excluded')
                if any(p.is_symlink() for p in [path, *path.parents] if p == base or base in p.parents):
                    raise ValueError('Upload paths must not traverse symlinks')
                if not path.is_file():
                    raise ValueError('Upload source must be a file in the agent workspace')
                return await self.tasks.upload(path, identity, arguments.get('document_id'))
        if name == 'wm_dispatch':
            return await self.dispatch(arguments['task_id'], arguments['node_id'], arguments['agent_name'], identity, runtime=arguments.get('runtime'))
        raise ValueError('Unknown tool or operation')

    async def chat(self, event):
        self.journal.append(event)
        leader = self.leader()
        if not self.cluster.is_leader:
            result = await self.remote(leader, '/cluster/chat', {'network_id': self.config.network_id, 'event': event,
                'history': self.journal.events(event['conversation_id'])}, timeout=3600)
            for item in result['events']:
                self.journal.append(item)
            return result
        return await self.answer(event)

    async def answer(self, event):
        if self.config.master_node_id and self.config.master_node_id != self.config.node_id:
            raise Unavailable('Wingman runs only on the configured Master; use local Lead while it is unavailable')
        if not self.cluster.is_leader:
            raise Unavailable('Leadership changed before the request arrived')
        if not self.config.agents:
            raise Unavailable('Local agents are disabled in this instance')
        self.journal.append(event)
        lock = self.chat_locks.setdefault(event['conversation_id'], asyncio.Lock())
        async with lock:
            selected = bind_policy(self.config, self.journal, 'coordinator:' + event['conversation_id'],
                                   event.get('agent') or self.config.components.agents.coordinator, event.get('runtime'))
            replies = [item for item in self.journal.events(event['conversation_id']) if item.get('reply_to') == event['request_id']]
            if replies:
                return {'reply': replies[-1], 'events': self.journal.events(event['conversation_id'])}
            marker = 'chat-request:' + event['request_id']
            if self.journal.get(marker):
                raise Unavailable('This request was interrupted; inspect its tasks before sending a new request')
            self.journal.set(marker, {'state': 'running', 'at': time.time()})
            identity = self.config.identity(event.get('agent') or self.config.components.agents.coordinator)
            async def callback(name, arguments):
                return await self.tool(identity, name, arguments)
            history = self.journal.events(event['conversation_id'])[-40:]
            prompt = 'Conversation history, including the latest human request:\n' + json.dumps(history)
            session = self.session_factory(self.config, self.journal, identity, event.get('agent') or self.config.components.agents.coordinator,
                'coordinator:' + event['conversation_id'], self.config.coordinator_workspace, callback,
                **({'runtime': event['runtime']} if event.get('runtime') else {}))
            try:
                text = await session.run(prompt)
                error = False
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                text, error = 'Wingman could not finish this request: ' + str(exc), True
            reply = {'id': uuid.uuid4().hex, 'request_id': event['request_id'],
                     'conversation_id': event['conversation_id'], 'role': 'assistant', 'text': text,
                     'actor': identity, 'agent': event.get('agent'), 'at': time.time(), 'reply_to': event['request_id'], 'error': error}
            reply['runtime'] = selected.runtime
            self.journal.append(reply)
            self.journal.set(marker, {'state': 'failed' if error else 'completed', 'reply_id': reply['id']})
            return {'reply': reply, 'events': self.journal.events(event['conversation_id'])}

    async def dispatch(self, task_id, node_id, agent_name, actor, mode='run', forwarded=False, runtime=None):
        if not self.cluster.is_leader:
            if forwarded:
                raise Unavailable('Leadership changed during dispatch')
            return await self.remote(self.leader(), '/api/dispatch', {
                'task_id': task_id, 'node_id': node_id, 'agent_name': agent_name, 'actor': actor,
                'mode': mode, 'forwarded': True, 'runtime': runtime})
        if agent_name not in self.config.components.agents.task_agents:
            raise ValueError('Unknown agent role')
        node = self.nodes().get(node_id)
        if not node:
            raise Unavailable('Execution node is outside the reachable membership')
        value = await self.tasks.task(task_id)
        identity = f'{agent_name}@{node["host_name"]}'
        if mode == 'run':
            if value['role'] != agent_name:
                raise ValueError('Task role does not match the requested agent')
            if value['status'] != 'todo':
                return {'task_id': task_id, 'status': value['status']}
            if value['assignee'] != identity:
                value = await self.tasks.update(task_id, actor, {'assignee': identity})
        elif mode == 'review':
            if value['status'] != 'review' or identity == value['submitted_by']:
                raise ValueError('Review requires a different agent and a submitted task')
            if value.get('reviewer') and identity != value['reviewer']:
                raise ValueError('Review is assigned to a different agent')
        else:
            raise ValueError('Unknown execution mode')
        request = {'task_id': task_id, 'agent_name': agent_name, 'mode': mode,
                   'leader_id': self.config.node_id, 'term': self.cluster.term, 'view': self.cluster.view, 'runtime': runtime}
        if node_id == self.config.node_id:
            return await self.execute(request)
        return await self.remote(node, '/api/execute', request)

    async def execute(self, request):
        if request['agent_name'] not in self.config.components.agents.task_agents:
            raise ValueError('Unknown task agent')
        policy(self.config, request['agent_name'], request.get('runtime'), self.journal)
        if (request['leader_id'] != self.cluster.leader_id or request['view'] != self.cluster.view
                or request['term'] != self.cluster.term):
            raise Unavailable('Dispatch does not match this node\'s elected leader')
        if not self.config.agents:
            raise Unavailable('Agents are disabled on this node')
        task_id = request['task_id']
        if task_id in self.active:
            return {'task_id': task_id, 'status': 'running'}
        if len(self.active) >= self.config.capacity:
            raise Unavailable('Execution node is at capacity')
        value = await self.tasks.task(task_id)
        identity = self.config.identity(request['agent_name'])
        if request['mode'] == 'run' and (value['status'] != 'todo' or value['assignee'] != identity):
            raise ValueError('Task is not assigned and ready for this agent')
        if request['mode'] == 'review' and (value['status'] != 'review' or value['submitted_by'] == identity):
            raise ValueError('Task cannot be reviewed by this agent')
        if request['mode'] == 'review' and value.get('reviewer') and identity != value['reviewer']:
            raise ValueError('Review is assigned to a different agent')
        # Recheck after the network await: duplicate requests must not launch twice.
        if task_id in self.active:
            return {'task_id': task_id, 'status': 'running'}
        if len(self.active) >= self.config.capacity:
            raise Unavailable('Execution node is at capacity')
        job = asyncio.create_task(self.work(value, request, identity))
        self.active[task_id] = {'task': job, 'actor': identity, 'mode': request['mode']}
        return {'task_id': task_id, 'status': 'accepted', 'actor': identity}

    async def work(self, value, request, identity):
        task_id, token, renewer, turn = value['id'], None, None, None
        try:
            if request['mode'] == 'run':
                value = await self.tasks.request('POST', '/api/tasks/' + key(task_id) + '/claim',
                    {'actor': identity, 'expected_version': value['version'], 'lease_seconds': 90})
                token = value['lease']['token']
            project = await self.tasks.request('GET', '/api/projects/' + key(value['project_id']))
            cwd = self.config.workspace / value['project_id']
            if not cwd.resolve().is_relative_to(self.config.workspace.resolve()):
                raise ValueError('Project workspace escapes the configured root')
            async def callback(name, arguments):
                return await self.tool(identity, name, arguments, task_id, token)
            async def step(item):
                latest = await self.tasks.task(task_id)
                if latest['status'] == ('in_progress' if token else 'review'):
                    await self.tasks.update(task_id, identity, {'progress':
                        f'Agent step: {item.get("type", "unknown")} ({item.get("id", "")})'}, token)
            session = self.session_factory(self.config, self.journal, identity, request['agent_name'],
                f'{task_id}:{request["mode"]}:{value["lease_generation"]}', cwd, callback, on_step=step, project_id=value['project_id'],
                **({'runtime': request['runtime']} if request.get('runtime') else {}))
            prompt = 'Project and assigned task:\n' + json.dumps({'project': project, 'task': value})
            if request['mode'] == 'review':
                prompt += ('\nReview this task independently. Inspect its artifacts and rerun its tests. '
                           'Update the original task to done if verified, or todo with concrete feedback if it needs rework. '
                           'Do not create another review task. ')
                assignee_host = (value.get('assignee') or '').partition('@')[2]
                if assignee_host == self.config.host_name:
                    prompt += 'The worker workspace is this local project directory.'
                else:
                    prompt += ('The worker is on another host. Use the exact artifact URLs and checksums in '
                               'the task evidence to fetch source/test artifacts into your own workspace; '
                               'do not assume the worker\'s local files exist here. Verify the served app '
                               'from this separate host after the implementation session has ended. '
                               'If remote artifacts or verification evidence are missing, request concrete rework.')
            async def renew():
                while True:
                    await asyncio.sleep(self.renew_seconds)
                    latest = await self.tasks.task(task_id)
                    if latest['status'] != 'in_progress':
                        return
                    await self.tasks.request('POST', '/api/tasks/' + key(task_id) + '/renew',
                        {'actor': identity, 'token': token, 'lease_seconds': 90})
            turn = asyncio.create_task(session.run(prompt))
            if token:
                renewer = asyncio.create_task(renew())
                finished, _ = await asyncio.wait([turn, renewer], return_when=asyncio.FIRST_COMPLETED)
                if renewer in finished:
                    await renewer  # A lease failure must interrupt local execution.
            result = await turn
            latest = await self.tasks.task(task_id)
            if latest['status'] == 'in_progress':
                await self.tasks.update(task_id, identity, {'status': 'blocked', 'progress':
                    'Agent turn ended without a review submission. ' + result[-12000:]}, token)
            elif latest['status'] == 'review' and request['mode'] == 'review':
                await self.tasks.update(task_id, identity, {'progress':
                    'Review did not reach a decision. ' + result[-12000:]})
            self.journal.set('execution:' + task_id, {'actor': identity, 'status': 'finished', 'at': time.time()})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if turn:
                turn.cancel()
                await asyncio.gather(turn, return_exceptions=True)
            self.journal.set('execution:' + task_id, {'actor': identity, 'status': 'failed', 'error': str(exc), 'at': time.time()})
            with suppress(Exception):
                latest = await self.tasks.task(task_id)
                if token and latest['status'] == 'in_progress':
                    await self.tasks.update(task_id, identity, {'status': 'blocked', 'progress': str(exc)}, token)
        finally:
            for future in [turn, renewer]:
                if future:
                    future.cancel()
            await asyncio.gather(*[future for future in [turn, renewer] if future], return_exceptions=True)
            self.active.pop(task_id, None)

    async def schedule_once(self):
        values = await self.tasks.tasks()
        self.tasks_online = True
        if not self.cluster.is_leader or not self.config.agents:
            return
        if self.config.master_node_id and self.config.master_node_id != self.config.node_id:
            return
        nodes = self.nodes()
        counts = {node_id: sum(value['status'] == 'in_progress' and value['assignee']
                               and value['assignee'].endswith('@' + node['host_name']) for value in values)
                  for node_id, node in nodes.items()}
        for value in values:
            if not self.cluster.is_leader:
                return
            if value['status'] == 'todo':
                if any(next((dep['status'] for dep in values if dep['id'] == identifier), None) != 'done'
                       for identifier in value['depends_on']):
                    continue
                choices = [node_id for node_id, node in nodes.items()
                           if counts[node_id] < node['capacity'] and (not value['assignee']
                           or value['assignee'] == f'{value["role"]}@{node["host_name"]}')]
                if not choices:
                    continue
                target = min(choices, key=lambda node_id: (counts[node_id] / nodes[node_id]['capacity'], node_id))
                try:
                    await self.dispatch(value['id'], target, value['role'], self.config.identity(self.config.components.agents.coordinator))
                    counts[target] += 1
                except (Unavailable, TaskServiceError, httpx.HTTPError):
                    continue
            elif value['status'] == 'review':
                review_identity = value.get('reviewer') or value['assignee']
                target = next((node_id for node_id, node in nodes.items()
                               if review_identity and review_identity.endswith('@' + node['host_name'])), None)
                if target is not None and counts[target] < nodes[target]['capacity']:
                    reviewer = (value['reviewer'].split('@', 1)[0] if value.get('reviewer') else
                                next((name for name in self.config.components.agents.reviewers
                                      if f'{name}@{nodes[target]["host_name"]}' != value['submitted_by']), None))
                    if reviewer is None:
                        continue
                    try:
                        await self.dispatch(value['id'], target, reviewer, self.config.identity(self.config.components.agents.coordinator), mode='review')
                        counts[target] += 1
                    except (Unavailable, TaskServiceError, httpx.HTTPError):
                        continue

    async def schedule(self):
        while True:
            try:
                await self.schedule_once()
                self.error = None
            except Exception as exc:
                self.error, self.tasks_online = str(exc), False
            await asyncio.sleep(2)

    async def close(self):
        pending = [value['task'] for value in self.active.values()]
        for future in pending:
            future.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await self.tasks.close()
        await self.http.aclose()
