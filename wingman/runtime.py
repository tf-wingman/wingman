import asyncio
import contextlib
import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path
from .codex import Codex
from .prompts import instructions
from .store import dumps
from .tools import CORPORATE_READ, ToolService, TOOLS
from .hosts import Host
from .remote_launcher import verify_workspace


class Runtime:
    def __init__(self, config, store):
        self.config, self.s = config, store
        self.tools = ToolService(store)
        self.hosts = config.hosts or {'mac': Host('mac', str(config.root), config.concurrency)}
        if 'mac' not in self.hosts:
            raise ValueError('The Mac coordinator host is required')
        self.host_online = {hid: False for hid in self.hosts}
        self.host_errors = {hid: None for hid in self.hosts}
        self.retry_attempts = {hid: 0 for hid in self.hosts}
        self.next_retry_at = {hid: None for hid in self.hosts}
        self.last_heartbeat = {hid: None for hid in self.hosts}
        self.endpoint_index = {hid: 0 for hid in self.hosts}
        self.connected_host = dict(self.hosts)
        self.started_hosts = set()
        self.connecting = {hid: False for hid in self.hosts}
        self.transport_exited = {hid: False for hid in self.hosts}
        self.host_locks = {hid: asyncio.Lock() for hid in self.hosts}
        self.host_tasks = {hid: set() for hid in self.hosts}
        self.models = {}
        self.clients = {}
        for hid, spec in self.hosts.items():
            self.clients[hid] = self.new_client(hid)
        self.codex = self.clients['mac']
        self.loaded = set()
        self.turn_done = {}
        self.active = set()
        self.online = False
        self.error = None
        self.stopping = False
        self.s.set_meta('default_project_host', config.default_project_host)
        for hid in self.hosts:
            self.s.corporate_agent(hid)
        self.publish_hosts()

    def new_client(self, hid):
        # Old transports cannot deliver late callbacks into a replacement session.
        async def event(msg):
            if self.clients.get(hid) is client:
                await self.on_event(msg, hid)
        async def request(msg):
            if self.clients.get(hid) is not client or not self.host_online[hid]:
                raise RuntimeError('Stale execution-host connection')
            return await self.on_request(msg, hid)
        client = Codex(self.config, event, request, host=self.connected_host[hid])
        return client

    def publish_hosts(self):
        self.s.set_meta('execution_hosts', {hid: {
            'root': h.root, 'capacity': h.capacity, 'ssh_target': h.ssh_target,
            'online': self.online if hid == 'mac' else self.host_online[hid],
            'error': self.host_errors[hid],
            'reconnecting': self.connecting[hid], 'retry_attempts': self.retry_attempts[hid],
            'next_retry_at': self.next_retry_at[hid],
            'last_heartbeat': self.last_heartbeat[hid],
            'connected_via': self.connected_host[hid].ssh_target if self.host_online[hid] else None,
        } for hid, h in self.hosts.items()})

    async def mirror(self, project_id):
        if not project_id:
            return
        project = self.s.one('select host_id from projects where id=?', (project_id,))
        if project:
            spec = self.connected_host.get(project['host_id'])
            if spec and spec.ssh_target:
                await spec.sync(self.s, project_id)

    async def check_account(self, hid, client):
        if self.hosts[hid].account:
            response = await client.rpc('account/read', {'refreshToken': False}, timeout=10)
            if not response.get('account'):
                raise RuntimeError('Codex is signed out on this host; waiting for its authorized user to sign in')

    def retry_later(self, hid):
        if not self.stopping:
            delay = min(self.config.host_retry_max_seconds,
                        self.config.host_retry_seconds * 2 ** min(self.retry_attempts[hid], 16))
            self.retry_attempts[hid] += 1
            self.next_retry_at[hid] = time.time() + delay

    async def start_host(self, hid):
        async with self.host_locks[hid]:
            self.started_hosts.add(hid)
            self.connecting[hid] = True
            self.host_online[hid] = False
            self.publish_hosts()
            try:
                # Close the owned session before recovering interrupted jobs or resuming threads.
                old = self.clients[hid]
                await old.close()
                tasks = list(self.host_tasks[hid])
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self.s.recover_host(hid)
                actors = {a['id'] for a in self.s.rows('select id from agents where host_id=?', (hid,))}
                self.loaded.difference_update(actors)
                self.turn_done = {key: value for key, value in self.turn_done.items() if key[0] != hid}
                spec = self.hosts[hid]
                if spec.targets:
                    selected = spec.targets[self.endpoint_index[hid] % len(spec.targets)]
                    self.connected_host[hid] = replace(spec, ssh_target=selected, alternates=())
                else:
                    verify_workspace(Path(spec.root), spec.account)
                    Path(spec.root).mkdir(parents=True, exist_ok=True)
                client = self.new_client(hid)
                self.clients[hid] = client
                self.transport_exited[hid] = False
                if hid == 'mac':
                    self.codex = client
                # Bound a stalled SSH/app-server handshake, not only TCP connection setup.
                async with asyncio.timeout(20):
                    await client.start()
                    await self.check_account(hid, client)
                    available = (await client.rpc('model/list', {})).get('data', [])
                    if spec.ssh_target:
                        await self.connected_host[hid].sync(self.s)
                if self.transport_exited[hid]:
                    raise ConnectionError('Codex transport closed during host initialization')
                model = self.config.model or next((m['model'] for m in available if m.get('isDefault')), None)
                if not model and available:
                    model = available[0]['model']
                if not model or (self.config.model and model not in {m['model'] for m in available}):
                    raise RuntimeError('Configured/default Codex model unavailable on ' + hid)
                self.models[hid] = model
                self.host_online[hid], self.host_errors[hid] = True, None
                if hid == 'mac':
                    self.model, self.online, self.error = model, True, None
                    self.s.set_meta('model', model)
                self.retry_attempts[hid], self.next_retry_at[hid] = 0, None
                self.last_heartbeat[hid] = time.time()
                self.s.event('host.ready', {'host_id': hid, 'model': model, 'transport_pid': client.proc.pid})
            except Exception as exc:
                with contextlib.suppress(Exception):
                    await self.clients[hid].close()
                error = 'SSH/Codex handshake timed out after 20 seconds' if isinstance(exc, TimeoutError) else str(exc)
                self.host_online[hid], self.host_errors[hid] = False, error
                if hid == 'mac':
                    self.online, self.error = False, error
                self.endpoint_index[hid] += 1
                self.retry_later(hid)
                self.s.event('host.start_error', {'host_id': hid, 'error': error})
            finally:
                self.connecting[hid] = False
                self.publish_hosts()

    async def start(self):
        await asyncio.gather(*(self.start_host(hid) for hid in self.hosts))
        if not self.host_online['mac']:
            raise RuntimeError(self.host_errors['mac'])
        self.s.event('runtime.ready', {'model': self.model, 'pid': self.codex.proc.pid})

    async def reconnect_hosts(self):
        async def watch(hid):
            while not self.stopping:
                if not self.host_online[hid] and not self.connecting[hid] and (
                        self.next_retry_at[hid] is None or time.time() >= self.next_retry_at[hid]):
                    self.s.event('host.retry', {'host_id': hid, 'attempt': self.retry_attempts[hid]})
                    await self.start_host(hid)
                elif self.host_online[hid] and time.time() - (self.last_heartbeat[hid] or 0) >= self.config.host_heartbeat_seconds:
                    try:
                        await self.check_account(hid, self.clients[hid])
                        await self.clients[hid].rpc('model/list', {}, timeout=10)
                    except Exception:
                        self.s.event('host.heartbeat_failed', {'host_id': hid})
                        await self.clients[hid].close()
                        if self.host_online[hid]:
                            await self.on_event({'method': 'wingman/runtimeExited'}, hid)
                    else:
                        if self.host_online[hid]:
                            self.last_heartbeat[hid] = time.time()
                            self.publish_hosts()
                await asyncio.sleep(min(1, self.config.host_retry_seconds))
        await asyncio.gather(*(watch(hid) for hid in self.hosts if hid != 'mac' or hid in self.started_hosts))

    async def on_request(self, message, host_id='mac'):
        p = message.get('params', {})
        actor = self.s.one('select * from agents where thread_id=? and host_id=?', (p.get('threadId'), host_id))
        if message['method'] == 'item/tool/call':
            if not actor:
                return {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'Unknown Wingman thread'}]}
            try:
                a = p['arguments']
                if isinstance(a, str):
                    a = json.loads(a)
                call_id = p['threadId'] + ':' + p['callId']
                result = self.tools.call(call_id, actor['id'], p['tool'], a)
                success = True
                if p['tool'] not in {'wm_status', 'wm_corporate_read'}:
                    pid = a.get('project_id') or actor['project_id']
                    if p['tool'] == 'wm_project_create':
                        pid = a['slug']
                    if p['tool'] == 'wm_question_answer':
                        q = self.s.one('select project_id from questions where id=?', (a['question_id'],))
                        pid = q['project_id'] if q else pid
                    try:
                        await self.mirror(pid)
                    except Exception as exc:
                        self.s.event('host.mirror_error', {'project_id': pid, 'error': str(exc)}, actor['id'], pid)
                        if isinstance(result, dict):
                            result = {**result, 'mirror_warning': str(exc), 'canonical_state_committed': True}
            except Exception as exc:
                result, success = {'error': str(exc)}, False
                self.s.event('tool.error', {'tool': p.get('tool'), 'error': str(exc)}, actor['id'], actor['project_id'])
            return {'success': success, 'contentItems': [{'type': 'inputText', 'text': dumps(result)}]}
        if message['method'] == 'item/tool/requestUserInput' and actor:
            # Persist native model questions too, so they do not deadlock the wire waiting for a UI.
            if actor['role'] in {'ProductMaster', 'TechMaster'}:
                q = self.tools.call(str(message['id']) + ':native', actor['id'], 'wm_question',
                                    {'project_id': actor['project_id'], 'context': 'Codex native clarification',
                                     'questions': dumps(p.get('questions', []))})
                answers = {item['id']: {'answers': [f'Question persisted as {q["id"]}; human response will arrive in a later turn. Yield now.']}
                           for item in p.get('questions', [])}
                return {'answers': answers}
            return {'answers': {item['id']: {'answers': ['Escalate through Wingman masters/Butler; yield for a later answer.']}
                                for item in p.get('questions', [])}}
        self.s.event('provider.request_unhandled', {'method': message['method']}, actor['id'] if actor else None)
        # Full-access/never threads should not request ordinary approval. Reject unexpected requests,
        # letting the model report a blocker through the organization instead of inventing approval.
        if 'requestApproval' in message['method']:
            return {'decision': 'decline'}
        raise RuntimeError('Unsupported provider request: ' + message['method'])

    async def on_event(self, msg, host_id='mac'):
        method, p = msg.get('method', ''), msg.get('params', {})
        tid = p.get('threadId')
        actor = self.s.one('select * from agents where thread_id=? and host_id=?', (tid, host_id)) if tid else None
        if actor:
            self.s.execute('update agents set last_activity=? where id=?', (time.time(), actor['id']))
        if method == 'item/completed' and actor:
            item = p.get('item', {})
            if item.get('type') == 'agentMessage':
                self.s.execute('update agents set last_message=? where id=?', (item.get('text', '')[-16000:], actor['id']))
        elif method == 'turn/completed':
            turn = p['turn']
            self.turn_done[(host_id, turn['id'])] = turn
            self.s.event('turn.completed', {'turn_id': turn['id'], 'status': turn['status'], 'error': turn.get('error')},
                         actor['id'] if actor else None, actor['project_id'] if actor else None)
        elif method == 'error':
            self.s.event('provider.error', p, actor['id'] if actor else None)
        elif method == 'wingman/runtimeExited':
            self.transport_exited[host_id] = True
            self.host_online[host_id] = False
            self.host_errors[host_id] = 'Owned Codex transport exited; automatic reconnection pending'
            if host_id == 'mac':
                self.online = False
                self.error = self.host_errors[host_id]
            if not self.connecting[host_id] and self.next_retry_at[host_id] is None:
                self.endpoint_index[host_id] += 1
                self.retry_later(host_id)
            self.publish_hosts()
            if not self.stopping:
                self.s.event('host.offline', {'host_id': host_id, 'error': self.host_errors[host_id]})

    async def ensure_thread(self, actor):
        hid = actor['host_id']
        spec, client = self.hosts[hid], self.clients[hid]
        workspace = spec.workspace(actor['project_id'])
        if not spec.ssh_target:
            verify_workspace(Path(workspace), spec.account)
            Path(workspace).mkdir(parents=True, exist_ok=True)
        if actor['id'] in self.loaded:
            return actor['thread_id']
        await self.mirror(actor['project_id'])
        params = {'cwd': workspace, 'model': self.models[hid], 'sandbox': 'danger-full-access',
                  'approvalPolicy': 'never', 'developerInstructions': instructions(actor, spec.root),
                  'dynamicTools': [TOOLS[0], CORPORATE_READ] if actor['role'] == 'CorporateFixer' else TOOLS}
        if actor['thread_id']:
            params.pop('dynamicTools')  # Restored from durable rollout metadata on resume.
            response = await client.rpc('thread/resume', {**params, 'threadId': actor['thread_id'], 'excludeTurns': True})
        else:
            response = await client.rpc('thread/start', params)
            tid = response['thread']['id']
            self.s.execute('update agents set thread_id=? where id=?', (tid, actor['id']))
            await client.rpc('thread/name/set', {'threadId': tid, 'name': 'Wingman · ' + actor['id']})
        self.loaded.add(actor['id'])
        return response['thread']['id']

    async def run_job(self, job):
        s = self.s
        actor = s.one('select * from agents where id=?', (job['agent_id'],))
        hid = actor['host_id']
        try:
            tid = await self.ensure_thread(actor)
            if actor['role'] == 'CorporateFixer':
                s.execute("update agents set last_message='' where id=?", (actor['id'],))
            response = await self.clients[hid].rpc('turn/start', {'threadId': tid, 'input': [{'type': 'text',
                'text': f'Wingman durable inbox job {job["id"]}; kind={job["kind"]}; attempt={job["attempts"]}.\n' + job['body']}]})
            turn_id = response['turn']['id']
            s.execute('update jobs set turn_id=? where id=?', (turn_id, job['id']))
            # No arbitrary turn deadline: real development can take time. Health audits watch progress.
            key = (hid, turn_id)
            while key not in self.turn_done:
                if not (self.online if hid == 'mac' else self.host_online[hid]):
                    raise RuntimeError(self.host_errors[hid])
                await asyncio.sleep(.2)
            result = self.turn_done.pop(key)
            if result['status'] != 'completed':
                raise RuntimeError('Turn ended ' + result['status'] + ': ' + dumps(result.get('error')))
            with s.tx():
                s.execute("update jobs set state='completed',finished=? where id=?", (time.time(), job['id']))
                s.execute("update agents set state='idle',error=null where id=?", (actor['id'],))
                if actor['role'] == 'CorporateFixer':
                    report = s.one('select last_message from agents where id=?', (actor['id'],))['last_message']
                    s.corporate_result(job, report or 'The turn ended without a verified report.')
        except asyncio.CancelledError:
            # Keep running state for startup recovery; do not assume a cancelled coroutine undid effects.
            raise
        except Exception as exc:
            if not self.host_online[hid]:
                # Recovery waits for old-session cleanup. Keep the claim until then, so
                # queued work cannot overlap the interrupted turn or burn retry attempts offline.
                s.event('job.transport_interrupted', {'job_id': job['id'], 'error': str(exc)}, actor['id'], actor['project_id'])
                return
            with s.tx():
                s.execute("update jobs set state='failed',error=?,finished=? where id=?", (str(exc), time.time(), job['id']))
                s.execute("update agents set state='error',error=? where id=?", (str(exc), actor['id']))
                s.event('job.failed', {'job_id': job['id'], 'error': str(exc)}, actor['id'], actor['project_id'])
                if actor['role'] == 'CorporateFixer':
                    s.corporate_result(job, 'Execution failed: ' + str(exc))
                elif actor['id'] != 'ProjectMaster':
                    s.enqueue('ProjectMaster', f'Agent {actor["id"]} job {job["id"]} failed: {exc}. '
                              'Inspect durable state, coordinate a bounded recovery or escalate through Butler.',
                              actor['project_id'], 'failure', 'job-failure:' + job['id'])

    async def schedule(self):
        while True:
            self.s.set_meta('heartbeat', time.time())
            if self.online:
                while len(self.active) < self.config.concurrency:
                    counts = {r['host_id']: r['n'] for r in self.s.rows("select a.host_id,count(*) n from jobs j join agents a on a.id=j.agent_id where j.state='running' group by a.host_id")}
                    allowed = [hid for hid, spec in self.hosts.items() if
                               (self.online if hid == 'mac' else self.host_online[hid]) and counts.get(hid, 0) < spec.capacity]
                    local_background = self.s.one("select count(*) n from jobs j join agents a on a.id=j.agent_id where j.state='running' and a.host_id='mac' and j.agent_id!='Butler'")['n']
                    reserve_mac = self.hosts['mac'].capacity > 1 and local_background >= self.hosts['mac'].capacity - 1
                    background = self.s.one("select count(*) n from jobs where state='running' and agent_id!='Butler'")['n']
                    reserve_global = self.config.concurrency > 1 and background >= self.config.concurrency - 1
                    job = self.s.claim_job(butler_only=reserve_global, allowed_hosts=allowed, mac_butler_only=reserve_mac)
                    if not job:
                        break
                    task = asyncio.create_task(self.run_job(job))
                    self.active.add(task)
                    task.add_done_callback(self.active.discard)
                    hid = self.s.one('select host_id from agents where id=?', (job['agent_id'],))['host_id']
                    self.host_tasks[hid].add(task)
                    task.add_done_callback(self.host_tasks[hid].discard)
            await asyncio.sleep(.3)

    async def audit(self):
        while True:
            await asyncio.sleep(min(30, self.config.audit_seconds))
            s, now = self.s, time.time()
            if now - s.meta('last_audit', 0) < self.config.audit_seconds:
                continue
            s.set_meta('last_audit', now)
            problems = {
                'stalled_tickets': s.rows("select id,project_id,title,status,assignee,updated from tickets where status in ('blocked','in_progress','queued','review') and updated<?", (now - self.config.audit_seconds,)),
                'errors': s.rows("select id,project_id,error from agents where state='error' and role!='CorporateFixer'"),
                'silent_active_agents': s.rows("select id,project_id,last_activity from agents where state='running' and role!='CorporateFixer' and last_activity<?", (now - self.config.audit_seconds,)),
                'idle_unfinished_projects': s.rows("""select p.id,p.status,p.updated from projects p
                    where p.status!='completed' and p.updated<?
                    and (p.status!='awaiting_user' or not exists
                        (select 1 from questions q where q.project_id=p.id and q.status='open'))
                    and not exists(select 1 from jobs j where j.project_id=p.id and j.state in ('queued','running'))""",
                    (now - self.config.audit_seconds,)),
                'unaccepted_projects': s.rows("select p.id from projects p where p.status not in ('completed','awaiting_user') and exists(select 1 from tickets t where t.project_id=p.id) and not exists(select 1 from tickets t where t.project_id=p.id and t.status!='done')"),
            }
            if not any(problems.values()):
                continue
            digest = hashlib.sha256(dumps(problems).encode()).hexdigest()
            if digest == s.meta('audit_digest') and now - s.meta('audit_last_wakeup', 0) < 900:
                continue
            if s.one("select id from jobs where agent_id='ProjectMaster' and kind='audit' and state in ('queued','running')"):
                continue
            with s.tx():
                s.set_meta('audit_digest', digest)
                s.set_meta('audit_last_wakeup', now)
                s.enqueue('ProjectMaster', 'Periodic progress audit. Investigate and resolve actionable blockers; '
                          'respect active workers and avoid duplicate questions.\n' + dumps(problems),
                          kind='audit', dedupe='audit:' + str(int(now)))
                s.event('audit.wakeup', problems, 'ProjectMaster')

    async def close(self):
        self.stopping = True
        for task in list(self.active):
            task.cancel()
        if self.active:
            await asyncio.gather(*self.active, return_exceptions=True)
        await asyncio.gather(*(client.close() for client in self.clients.values()), return_exceptions=True)
