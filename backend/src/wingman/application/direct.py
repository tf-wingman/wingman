"""Local Ego and its exclusively owned Minions, independent of Tasks/Butler."""
import asyncio
import json
from pathlib import Path
import time
import uuid

from wingman.agents.policy import bind_policy, policy
from wingman.agents.session import AgentSession, tool

MINION_TOOLS = [tool('wm_minions',
    'Manage only this node\'s human-owned Minion threads. Search before ambiguous continuation; ask the human if unclear. '
    'Create a fresh thread for new work, supplying title and the complete initial task in text. '
    'Create immediately runs that task. Append only by the Wingman Minion ID returned here. Runtime is chosen before start.',
    {'operation': {'type': 'string', 'enum': ['search', 'get', 'create', 'append']},
     'query': {'type': 'string'}, 'minion_id': {'type': 'string'}, 'title': {'type': 'string'},
     'text': {'type': 'string', 'description': 'Required for create and append; include the full task and constraints.'},
     'request_id': {'type': 'string'},
     'backend': {'type': 'string', 'enum': ['opencode', 'codex']},
     'directory': {'type': 'string', 'description': 'Optional project directory relative to configured project root.'}}, ['operation'])]


def direct_charter(config, role, cwd):
    common = f'''You are {config.identity(role)}. Talk directly with the human. Your workspace is {cwd}.
Use the configured project root {config.workspace} for user projects. Keep project source,
notes, environments and runtime files within that project's directory. Use uv/nvm/rustup.
Never inspect or resume Butler, Worker, ProductMaster, TechMaster, CorporateFixer,
Seeker, Hunter, desktop, or other unmanaged coding-agent threads. Do not read runtime
session databases or authentication files. Do not use Tasks, project planning or
cluster agent infrastructure. Never edit Wingman source or credentials. Keep private
paths, accounts and machine details in ignored configuration. Never commit secrets.
Excluded paths, never probe or traverse: {json.dumps(config.excluded_paths)}.
'''
    if role == 'Ego':
        return common + '''You are available on this node regardless of cluster leadership.
For work requests use wm_minions to start an independent coding thread. Honor an explicit
request for a new thread. Always pass the full initial request in create's text field;
the tool starts the Minion and returns its actual result. If the human wants an empty
thread, give the Minion an initial request to greet the human and ask what to work on.
For continuation, search only the owned Minion registry and inspect
its history, then append to that specific Minion. If intent or matching thread is ambiguous,
search first and ask the human if still unclear. Honor explicit Codex selection before start;
otherwise use OpenCode. Runtime cannot change on a started thread. Report Minion IDs so the
human can resume them from any interface. Do not spawn coding CLI processes yourself.
'''
    return common + '''You are an independent coding thread managed only by Ego and the human.
Implement the human's request directly, run appropriate checks and report concrete results.
Continue this thread's work when asked. Do not spawn hidden agents or coding CLI sessions.
'''


class DirectRuntime:
    def __init__(self, config, journal, session_factory=AgentSession):
        self.config, self.journal, self.session_factory = config, journal, session_factory
        self.locks = {}
        self.running = set()
        journal.db.executescript('''
            create table if not exists minions (id text primary key, value text not null);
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

    def minions(self, query=''):
        values = [json.loads(row[0]) for row in self.journal.db.execute('select value from minions')]
        words = query.casefold().split()
        # Search exclusively this registry and its DB-owned messages, never runtime sessions.
        return [v for v in values if v['node_id'] == self.config.node_id and v['owner'] == 'human'
                and all(word in (v['id'] + ' ' + v['title'] + ' ' + ' '.join(
                    e['text'] for e in self.events('minion-' + v['id']))).casefold() for word in words)]

    def minion(self, identifier):
        return next((v for v in self.minions() if v['id'] == identifier), None)

    def require_minion(self, identifier):
        value = self.minion(identifier)
        if not value:
            raise ValueError('Unknown owned Minion; unmanaged agent threads are off limits')
        return value

    def create(self, title, backend=None, directory=None):
        identifier = uuid.uuid4().hex
        relative = Path(directory or ('minion-' + identifier))
        if relative.is_absolute() or '..' in relative.parts or not relative.parts:
            raise ValueError('Minion directory must be relative to the configured project root')
        cwd = self.config.workspace / relative
        if not cwd.resolve().is_relative_to(self.config.workspace):
            raise ValueError('Minion directory escapes project root')
        if any(p.is_symlink() for p in [cwd, *cwd.parents] if p == self.config.workspace or self.config.workspace in p.parents):
            raise ValueError('Minion directory cannot traverse symlinks')
        if any(cwd == Path(p).expanduser() or Path(p).expanduser() in cwd.parents for p in self.config.excluded_paths):
            raise ValueError('Minion directory is excluded')
        selected = policy(self.config, 'Minion', backend)
        value = {'id': identifier, 'title': title, 'backend': selected.backend, 'directory': str(cwd),
                 'node_id': self.config.node_id, 'owner': 'human', 'created_at': time.time()}
        self.journal.db.execute('insert into minions values (?,?)', (identifier, json.dumps(value)))
        return value

    async def tool(self, name, args):
        if name != 'wm_minions':
            raise ValueError('Ego can access only its owned Minions')
        operation = args['operation']
        if operation == 'search':
            return self.minions(args.get('query', ''))
        if operation == 'get':
            value = self.require_minion(args['minion_id'])
            return {**value, 'events': self.events('minion-' + value['id'])}
        if operation == 'create':
            if not args.get('text', '').strip():
                raise ValueError('Minion creation requires the complete initial task in text; no thread was created')
            value = self.create(args['title'], args.get('backend'), args.get('directory'))
            return {**value, 'result': await self.chat(args['text'], args.get('request_id') or uuid.uuid4().hex,
                value['id'], minion=True)}
        if operation == 'append':
            return await self.chat(args['text'], args.get('request_id') or uuid.uuid4().hex,
                                   args['minion_id'], minion=True, backend=args.get('backend'))
        raise ValueError('Unknown Minion operation')

    async def chat(self, text, request_id, conversation_id, minion=False, backend=None):
        if not self.config.agents:
            raise ValueError('Local agents are disabled')
        role = 'Minion' if minion else 'Ego'
        value = self.require_minion(conversation_id) if minion else None
        conversation = ('minion-' if minion else 'ego-') + conversation_id
        lock = self.locks.setdefault(conversation, asyncio.Lock())
        async with lock:
            selected = bind_policy(self.config, self.journal, conversation, role, backend or (value or {}).get('backend'))
            if value and value['backend'] != selected.backend:
                value['backend'] = selected.backend
                self.journal.db.execute('update minions set value=? where id=?',
                                        (json.dumps(value), value['id']))
            existing = next((e for e in self.events(conversation) if e['id'] == 'human-' + request_id), None)
            if existing and existing['text'] != text:
                raise ValueError('Request ID is already used by different input')
            event = existing or {'id': 'human-' + request_id, 'request_id': request_id, 'conversation_id': conversation,
                'role': 'user', 'text': text, 'actor': 'human', 'at': time.time()}
            self.append(event)
            replies = [e for e in self.events(conversation) if e.get('reply_to') == request_id]
            if replies:
                return {'reply': replies[-1], 'events': self.events(conversation)}
            marker = 'direct-request:' + request_id
            if self.journal.get(marker):
                raise ValueError('Request interrupted; inspect this thread before sending a new request')
            self.journal.set(marker, 'running')
            cwd = Path(value['directory']) if value else self.config.files / 'ego'
            session = self.session_factory(self.config, self.journal, self.config.identity(role), role,
                conversation, cwd, self.tool, backend=selected.backend,
                tools=[] if minion else MINION_TOOLS, instructions=direct_charter(self.config, role, cwd))
            job = asyncio.current_task()
            self.running.add(job)
            try:
                result = await session.run('Wingman database conversation, latest request last:\n' +
                                          json.dumps(self.events(conversation)[-80:]))
                error = False
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                result, error = role + ' could not finish this request: ' + str(exc), True
            finally:
                self.running.discard(job)
            reply = {'id': uuid.uuid4().hex, 'request_id': request_id, 'conversation_id': conversation,
                     'role': 'assistant', 'actor': self.config.identity(role), 'text': result, 'error': error,
                     'reply_to': request_id, 'at': time.time()}
            self.append(reply)
            self.journal.set(marker, 'failed' if error else 'completed')
            return {'reply': reply, 'events': self.events(conversation)}

    async def close(self):
        pending = list(self.running)
        for job in pending:
            job.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
