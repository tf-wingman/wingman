"""Local direct conversations and exclusively owned Worker instances."""
import asyncio
import json
from pathlib import Path
import time
import uuid

from wingman.application.policy import bind_policy
from wingman.application.session import AgentSession


class DirectRuntime:
    def __init__(self, config, journal, session_factory=AgentSession):
        self.config, self.journal, self.session_factory = config, journal, session_factory
        self.catalog = config.components.agents
        self.locks, self.running = {}, set()
        journal.db.executescript('''
            create table if not exists workers (id text primary key, value text not null);
            create table if not exists direct_messages (id text primary key, value text not null);
        ''')

    def events(self, conversation):
        values = [json.loads(row[0]) for row in self.journal.db.execute('select value from direct_messages')]
        return sorted([v for v in values if v['conversation_id'] == conversation], key=lambda v: (v['at'], v['id']))

    def append(self, event):
        encoded = json.dumps(event, sort_keys=True)
        prior = self.journal.db.execute('select value from direct_messages where id=?', (event['id'],)).fetchone()
        if prior and prior[0] != encoded:
            raise ValueError('Request ID is already used by different input')
        self.journal.db.execute('insert or ignore into direct_messages values (?,?)', (event['id'], encoded))

    def workers(self, query='', owner=None):
        values = [json.loads(row[0]) for row in self.journal.db.execute('select value from workers')]
        words = query.casefold().split()
        return [v for v in values if v['node_id'] == self.config.node_id and (owner is None or v['owner'] == owner)
                and all(word in (v['id'] + ' ' + v['title'] + ' ' + ' '.join(
                    e['text'] for e in self.events('worker:' + v['id']))).casefold() for word in words)]

    def require_worker(self, identifier, owner=None):
        value = next((v for v in self.workers(owner=owner) if v['id'] == identifier), None)
        if not value:
            raise ValueError('Unknown owned Worker; unmanaged agent threads are off limits')
        return value

    def create(self, title, runtime=None, directory=None, agent=None, owner=None):
        identifier = 'w' + uuid.uuid4().hex
        relative = Path(directory or ('worker-' + identifier))
        if relative.is_absolute() or '..' in relative.parts or not relative.parts:
            raise ValueError('Worker directory must be relative to the configured project root')
        cwd = self.config.workspace / relative
        if not cwd.resolve().is_relative_to(self.config.workspace):
            raise ValueError('Worker directory escapes project root')
        if any(p.is_symlink() for p in [cwd, *cwd.parents] if p == self.config.workspace or self.config.workspace in p.parents):
            raise ValueError('Worker directory cannot traverse symlinks')
        if any(cwd == Path(p).expanduser() or Path(p).expanduser() in cwd.parents for p in self.config.excluded_paths):
            raise ValueError('Worker directory is excluded')
        name = agent or self.catalog.worker
        definition = self.catalog.require(name)
        override = {'runtime': runtime} if runtime else {}
        if definition.direct_capabilities is not None:
            override['capabilities'] = definition.direct_capabilities
        selection = self.config.components.selection(self.journal, name, override)
        value = dict(id=identifier, agent=name, selection=selection.model_dump(), title=title,
                     directory=str(cwd), node_id=self.config.node_id, owner=owner or self.catalog.lead,
                     created_at=time.time())
        self.journal.db.execute('insert into workers values (?,?)', (identifier, json.dumps(value)))
        return value

    async def tool(self, name, args, owner=None):
        owner = owner or self.catalog.lead
        if name != 'wm_workers':
            raise ValueError('Direct agents can access only their owned Workers')
        operation = args['operation']
        if operation == 'search':
            return self.workers(args.get('query', ''), owner)
        if operation == 'get':
            value = self.require_worker(args['worker_id'], owner)
            return {**value, 'events': self.events('worker:' + value['id'])}
        if operation == 'create':
            if not args.get('text', '').strip():
                raise ValueError('Worker creation requires the complete initial task in text; no thread was created')
            value = self.create(args['title'], args.get('runtime'), args.get('directory'), args.get('agent'), owner)
            return {**value, 'result': await self.chat(args['text'], uuid.uuid4().hex, value['id'], worker=True)}
        if operation == 'append':
            self.require_worker(args['worker_id'], owner)
            return await self.chat(args['text'], uuid.uuid4().hex, args['worker_id'], worker=True,
                                   runtime=args.get('runtime'))
        raise ValueError('Unknown Worker operation')

    async def chat(self, text, request_id, conversation_id, worker=False, runtime=None, agent=None):
        if not self.config.agents:
            raise ValueError('Local agents are disabled')
        value = self.require_worker(conversation_id) if worker else None
        name = value['agent'] if value else agent or self.catalog.lead
        self.catalog.require(name)
        identity = self.config.identity(value['id'] if value else name)
        conversation = 'worker:' + conversation_id if worker else 'direct:' + name + ':' + conversation_id
        lock = self.locks.setdefault(conversation, asyncio.Lock())
        async with lock:
            selection = self.journal.get('agent-selection:' + identity, value['selection']) if value else None
            initial_runtime = (selection or {}).get('runtime') if not self.journal.get('session-policy:' + conversation) else None
            selected = bind_policy(self.config, self.journal, conversation, name,
                                   runtime or initial_runtime)
            if value and value['selection']['runtime'] != selected.runtime:
                value['selection']['runtime'] = selected.runtime
                self.journal.db.execute('update workers set value=? where id=?', (json.dumps(value), value['id']))
            existing = next((e for e in self.events(conversation) if e['id'] == 'human-' + request_id), None)
            if existing and existing['text'] != text:
                raise ValueError('Request ID is already used by different input')
            event = existing or dict(id='human-' + request_id, request_id=request_id, conversation_id=conversation,
                                     role='user', text=text, actor='Commander', at=time.time())
            self.append(event)
            replies = [e for e in self.events(conversation) if e.get('reply_to') == request_id]
            if replies:
                return {'reply': replies[-1], 'events': self.events(conversation)}
            marker = 'direct-request:' + request_id
            if self.journal.get(marker):
                raise ValueError('Request interrupted; inspect this thread before sending a new request')
            self.journal.set(marker, 'running')
            cwd = Path(value['directory']) if value else self.config.files / name
            async def callback(tool, arguments):
                return await self.tool(tool, arguments, name)
            session = self.session_factory(self.config, self.journal, identity, name,
                conversation, cwd, callback, runtime=selected.runtime, selection=selection, direct=True)
            job = asyncio.current_task()
            self.running.add(job)
            try:
                result = await session.run('Wingman conversation, latest request last:\n' +
                                          json.dumps(self.events(conversation)[-80:]))
                error = False
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                result, error = name + ' could not finish this request: ' + str(exc), True
            finally:
                self.running.discard(job)
            reply = dict(id=uuid.uuid4().hex, request_id=request_id, conversation_id=conversation,
                         role='assistant', actor=identity, text=result, error=error,
                         reply_to=request_id, at=time.time())
            self.append(reply)
            self.journal.set(marker, 'failed' if error else 'completed')
            return {'reply': reply, 'events': self.events(conversation)}

    async def close(self):
        pending = list(self.running)
        for job in pending:
            job.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
