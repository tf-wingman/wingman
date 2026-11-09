"""Single authoritative SQLite store. Mutations compose inside caller transactions."""
from contextlib import contextmanager
from pathlib import Path
import json
import re
import sqlite3
import time
import uuid

ROLES = {'Butler', 'ProjectMaster', 'ProductMaster', 'TechMaster',
         'BackendCoder', 'FrontendCoder', 'MobileCoder', 'TestMaster', 'CorporateFixer', 'Seeker', 'Hunter'}
WORKERS = {'BackendCoder', 'FrontendCoder', 'MobileCoder', 'TestMaster'}
MASTER_ROLES = {'Butler', 'ProjectMaster', 'ProductMaster', 'TechMaster'}


def uid(prefix):
    return prefix + '-' + uuid.uuid4().hex[:12]


def dumps(value):
    return json.dumps(value, ensure_ascii=False, default=str)


class Store:
    def __init__(self, root: Path, work_root: Path | None = None):
        self.root = root.resolve()
        self.work_root = work_root.resolve() if work_root else self.root
        tracker = self.root / 'ProjectTracker'
        tracker.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(tracker / 'wingman.sqlite3', isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('pragma journal_mode=WAL')
        self.db.execute('pragma foreign_keys=ON')
        self.db.execute('pragma busy_timeout=5000')
        self.db.executescript('''
        create table if not exists meta(key text primary key,value text not null);
        create table if not exists projects(
          id text primary key,name text not null,request text not null,chat_id integer not null,
          status text not null default 'discovery',summary text not null default '',
          created real not null,updated real not null);
        create table if not exists agents(
          id text primary key,role text not null,project_id text references projects(id),
          thread_id text unique,state text not null default 'idle',last_activity real not null,
          last_message text not null default '',error text);
        create table if not exists jobs(
          id text primary key,agent_id text not null references agents(id),
          project_id text references projects(id),kind text not null,body text not null,
          state text not null default 'queued',attempts integer not null default 0,
          turn_id text,created real not null,started real,finished real,error text,
          dedupe text unique);
        create index if not exists jobs_queue on jobs(state,created);
        create unique index if not exists one_active_job on jobs(agent_id)
          where state='running';
        create table if not exists messages(
          id integer primary key autoincrement,room text not null,project_id text references projects(id),
          sender text not null,target text,body text not null,created real not null);
        create table if not exists documents(
          project_id text not null references projects(id),path text not null,content text not null,
          version integer not null,author text not null,updated real not null,
          primary key(project_id,path));
        create table if not exists tickets(
          id text primary key,project_id text not null references projects(id),key text not null,
          title text not null,role text not null,description text not null,acceptance text not null,
          deps text not null,paths text not null,status text not null default 'todo',
          assignee text references agents(id),evidence text not null default '',
          created real not null,updated real not null,unique(project_id,key));
        create table if not exists comments(
          id integer primary key autoincrement,ticket_id text not null references tickets(id),
          author text not null,body text not null,created real not null);
        create table if not exists questions(
          id text primary key,project_id text not null references projects(id),
          owner text not null references agents(id),context text not null,body text not null,
          answer text not null default '',status text not null default 'open',created real not null,
          answered real);
        create table if not exists telegram_updates(
          id integer primary key,payload text not null,accepted integer not null,created real not null);
        create table if not exists telegram_audio(
          update_id integer primary key references telegram_updates(id),
          body text not null,kind text not null,media text not null,
          state text not null default 'pending',attempts integer not null default 0,
          retry_at real not null default 0,error text,created real not null);
        create table if not exists outbox(
          id text primary key,chat_id integer not null,text text not null,question_id text,
          state text not null default 'pending',message_id integer,created real not null,error text);
        create table if not exists tool_calls(
          call_id text primary key,agent_id text not null,name text not null,result text not null,
          created real not null);
        create table if not exists events(
          id integer primary key autoincrement,kind text not null,agent_id text,
          project_id text,detail text not null,created real not null);
        ''')
        for table in ['projects', 'agents']:
            if 'host_id' not in {r['name'] for r in self.rows(f'pragma table_info({table})')}:
                self.execute(f"alter table {table} add column host_id text not null default 'mac'")
        agent_columns = {r['name'] for r in self.rows('pragma table_info(agents)')}
        for name, declaration in [('engine', "text not null default 'codex'"), ('model', 'text'), ('effort', 'text')]:
            if name not in agent_columns:
                self.execute(f'alter table agents add column {name} {declaration}')
        columns = {r['name'] for r in self.rows('pragma table_info(outbox)')}
        if 'sent_at' not in columns:
            self.execute('alter table outbox add column sent_at real')
        if 'fallback_for' not in columns:
            self.execute('alter table outbox add column fallback_for integer')
        self.execute('create unique index if not exists one_fallback_per_update on outbox(fallback_for)')
        from .maintenance import SCHEMA
        self.db.executescript(SCHEMA)
        if 'settings_base' not in {r['name'] for r in self.rows('pragma table_info(maintenance_tasks)')}:
            self.execute('alter table maintenance_tasks add column settings_base text')
        self.db.execute("""create table if not exists job_interrupts(
            id text primary key, job_id text not null references jobs(id), thread_id text not null,
            turn_id text not null, host_id text not null, actor text not null, state text not null,
            reason text not null, error text, created real not null,
            unique(job_id,turn_id))""")
        with self.tx():
            self.agent('Butler')
            self.agent('ProjectMaster')
            self.corporate_agent('mac')

    @contextmanager
    def tx(self):
        self.db.execute('begin immediate')
        try:
            yield
            self.db.execute('commit')
        except BaseException:
            self.db.execute('rollback')
            raise

    def rows(self, sql, args=()):
        return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, sql, args=()):
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def execute(self, sql, args=()):
        return self.db.execute(sql, args)

    def meta(self, key, default=None):
        row = self.one('select value from meta where key=?', (key,))
        return json.loads(row['value']) if row else default

    def set_meta(self, key, value):
        self.execute('insert into meta values(?,?) on conflict(key) do update set value=excluded.value',
                     (key, dumps(value)))

    def event(self, kind, detail, agent_id=None, project_id=None):
        self.execute('insert into events(kind,agent_id,project_id,detail,created) values(?,?,?,?,?)',
                     (kind, agent_id, project_id, dumps(detail), time.time()))

    def agent(self, role, project_id=None, instance='1'):
        if role not in ROLES:
            raise ValueError('Unknown agent role')
        if role in {'CorporateFixer', 'Seeker', 'Hunter'}:
            raise ValueError('This role is provisioned only by its private route')
        if role in {'Butler', 'ProjectMaster'}:
            project_id = None
            aid = role
        else:
            if not self.one('select id from projects where id=?', (project_id,)):
                raise ValueError('A valid project is required')
            if not re.fullmatch(r'[a-zA-Z0-9-]{1,24}', instance):
                raise ValueError('Invalid instance name')
            aid = f'{project_id}/{role}/{instance}'
        host_id = self.one('select host_id from projects where id=?', (project_id,))['host_id'] if project_id else 'mac'
        self.execute('insert or ignore into agents(id,role,project_id,last_activity,host_id) values(?,?,?,?,?)',
                     (aid, role, project_id, time.time(), host_id))
        return self.one('select * from agents where id=?', (aid,))

    def corporate_agent(self, host_id):
        aid = 'CorporateFixer' if host_id == 'mac' else f'CorporateFixer@{host_id}'
        self.execute('insert or ignore into agents(id,role,last_activity,host_id) values(?,?,?,?)',
                     (aid, 'CorporateFixer', time.time(), host_id))
        return aid

    def maintenance_agents(self, host_id):
        for role in ('Seeker', 'Hunter'):
            self.execute('insert or ignore into agents(id,role,last_activity,host_id) values(?,?,?,?)',
                         (role, role, time.time(), host_id))
            if not self.one("select id from jobs where agent_id=? and state in ('queued','running')", (role,)):
                self.execute('update agents set host_id=? where id=?', (host_id, role))

    def operator_job(self, actor, kind):
        job = self.one("select * from jobs where agent_id=? and kind=? and state='running'", (actor, kind))
        if not job:
            raise ValueError('This operation requires an active human Telegram request')
        request = json.loads(job['body'].split('\n[Runtime recovery:', 1)[0])
        chat = self.meta('chat_id')
        if chat is None or request.get('source') != 'authorized_human_telegram' or request.get('chat_id') != chat:
            raise ValueError('This operation requires the currently authorized operator')
        return job, request

    def corporate_result(self, job, text):
        self.enqueue('Butler', f"Private CorporateFixer result ({job['agent_id']}, {job['id']}):\n{text}",
                     kind='corporate_result', dedupe='corporate-result:' + job['id'])

    def enqueue(self, agent_id, body, project_id=None, kind='message', dedupe=None):
        if not self.one('select id from agents where id=?', (agent_id,)):
            raise ValueError('Unknown recipient')
        jid = uid('job')
        self.execute('insert or ignore into jobs(id,agent_id,project_id,kind,body,created,dedupe) values(?,?,?,?,?,?,?)',
                     (jid, agent_id, project_id, kind, body, time.time(), dedupe))
        if dedupe:
            return self.one('select * from jobs where dedupe=?', (dedupe,))
        return self.one('select * from jobs where id=?', (jid,))

    def message(self, sender, body, project_id=None, target=None, room='Room2'):
        if room not in {'Room1', 'Room2'}:
            raise ValueError('Unknown room')
        if any(name.startswith(('CorporateFixer', 'Maintenance')) or name in {'Seeker', 'Hunter'}
               for name in (sender, target or '')):
            raise ValueError('Private operators do not use project rooms')
        cur = self.execute('insert into messages(room,project_id,sender,target,body,created) values(?,?,?,?,?,?)',
                           (room, project_id, sender, target, body, time.time()))
        if target:
            self.enqueue(target, f'[{room}, from {sender}, project {project_id or "organization"}]\n{body}', project_id,
                         dedupe=f'message:{cur.lastrowid}')
        return {'message_id': cur.lastrowid, 'target': target, 'delivery': 'queued' if target else 'room_only'}

    def create_project(self, slug, name, request, chat_id, host_id=None):
        if not re.fullmatch(r'[a-z][a-z0-9-]{1,47}', slug) or slug in {'communication', 'projecttracker'}:
            raise ValueError('Use a lowercase slug with 2–48 characters')
        old = self.one('select * from projects where id=?', (slug,))
        if old:
            return old
        folder = self.project_workspace(slug)
        if folder.exists() and not (folder / 'DIRECTIVES').exists():
            raise ValueError('Directory already exists without Wingman directives')
        if not self.one('select id from telegram_updates where accepted=1 limit 1') and not self.meta('test_mode'):
            raise ValueError('A project must originate from an authorized Telegram request')
        known_chat = self.meta('chat_id')
        if known_chat and int(chat_id) != int(known_chat):
            raise ValueError('Unknown Telegram conversation')
        now = time.time()
        hosts = self.meta('execution_hosts', {})
        preferred = self.meta('default_project_host', 'mac')
        if host_id and host_id not in hosts:
            raise ValueError('Unknown project execution host')
        if not host_id:
            online = [hid for hid, host in hosts.items() if hid != 'mac' and host['online']]
            if preferred != 'mac' and online:
                counts = {r['host_id']: r['n'] for r in self.rows(
                    "select host_id,count(*) n from projects where status!='completed' group by host_id")}
                host_id = min(online, key=lambda hid: (counts.get(hid, 0) / hosts[hid]['capacity'], hid != preferred, hid))
            else:
                host_id = preferred
        self.execute('insert into projects(id,name,request,chat_id,created,updated,host_id) values(?,?,?,?,?,?,?)',
                     (slug, name, request, int(chat_id), now, now, host_id))
        for role in ['ProductMaster', 'TechMaster']:
            self.agent(role, slug)
        self.write_document(slug, 'DIRECTIVES/INDEX.md',
            '# ' + name + '\n\nRead SCOPES/ and SPECS/ for agreed behavior. RESEARCH/ records sources and alternatives.\n'
            'PLANS/ holds active implementation intent. HARNESS/ and RUNBOOKS/ explain running and testing.\n'
            'EVALS/ contains measured evidence. NOTES/ is non-authoritative.\n', 'ProjectMaster', 0)
        self.write_document(slug, 'DIRECTIVES/SCOPES/REQUEST.md', '# Original request\n\n' + request + '\n', 'ProjectMaster', 0)
        self.enqueue(f'{slug}/ProductMaster/1',
            f'New project {slug}. Human request:\n{request}\nAssess proportionate discovery, research where warranted, '
            'and ask real human questions through wm_question before committing unknown major product decisions. '
            'Proceed autonomously after answers, coordinating TechMaster.', slug, 'discovery', f'discovery:{slug}')
        self.message('ProjectMaster', f'New project created: {name} ({slug}). Tell the human it is being created. '
                     'ProductMaster is assessing discovery and will send questions.', slug, 'Butler', 'Room1')
        self.event('project.created', {'name': name}, 'ProjectMaster', slug)
        return self.one('select * from projects where id=?', (slug,))

    def project_workspace(self, project_id):
        workspace = (self.work_root / project_id).resolve()
        if workspace != self.work_root / project_id:
            raise ValueError('Project workspace must not redirect through a symlink')
        return workspace

    def document_path(self, project_id, path):
        if not self.one('select id from projects where id=?', (project_id,)):
            raise ValueError('Unknown project')
        if not path.startswith('DIRECTIVES/') or not path.endswith('.md'):
            raise ValueError('Shared documents must be Markdown inside DIRECTIVES/')
        base = self.project_workspace(project_id)
        destination = (base / path).resolve()
        if not destination.is_relative_to(base / 'DIRECTIVES'):
            raise ValueError('Document path escapes project DIRECTIVES')
        return destination

    def write_document(self, project_id, path, content, author, expected_version):
        self.document_path(project_id, path)
        old = self.one('select * from documents where project_id=? and path=?', (project_id, path))
        version = old['version'] if old else 0
        if expected_version != version:
            raise ValueError(f'Version conflict: current={version}, expected={expected_version}; read and reconcile')
        if len(content) > 250_000:
            raise ValueError('Document exceeds 250 KB')
        self.execute('''insert into documents values(?,?,?,?,?,?) on conflict(project_id,path) do update set
            content=excluded.content,version=excluded.version,author=excluded.author,updated=excluded.updated''',
            (project_id, path, content, version + 1, author, time.time()))
        return {'project_id': project_id, 'path': path, 'version': version + 1}

    def project_files(self):
        """Rebuildable, ordered projection. Called synchronously on the service event loop."""
        for project in self.rows('select * from projects'):
            base = self.project_workspace(project['id'])
            for section in ['SCOPES', 'SPECS', 'HARNESS', 'RESEARCH', 'PLANS', 'RUNBOOKS', 'EVALS', 'NOTES', 'DESIGNS']:
                folder = (base / 'DIRECTIVES' / section).resolve()
                if not folder.is_relative_to(base / 'DIRECTIVES'):
                    raise ValueError('Project directives escape their workspace')
                folder.mkdir(parents=True, exist_ok=True)
        for row in self.rows('select * from documents'):
            path = self.document_path(row['project_id'], row['path'])
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() or path.read_text() != row['content']:
                tmp = path.with_suffix('.md.tmp')
                tmp.write_text(row['content'])
                tmp.replace(path)
        for room in ['Room1', 'Room2']:
            path = self.root / 'Communication' / room / 'messages.md'
            path.parent.mkdir(parents=True, exist_ok=True)
            lines = [f'# {room}\n\nGenerated from ProjectTracker/wingman.sqlite3. Use Wingman tools to post.\n']
            for m in self.rows('select * from messages where room=? order by id', (room,)):
                stamp = time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(m['created']))
                lines.append(f'\n## {m["id"]} · {stamp} · {m["sender"]} → {m["target"] or "room"} · {m["project_id"] or "organization"}\n\n{m["body"]}\n')
            text = ''.join(lines)
            if not path.exists() or path.read_text() != text:
                temp = path.with_suffix('.md.tmp')
                temp.write_text(text)
                temp.replace(path)

    def claim_job(self, butler_only=False, allowed_hosts=None, mac_butler_only=False):
        with self.tx():
            if allowed_hosts is not None and not allowed_hosts:
                return None
            host_filter = '' if allowed_hosts is None else ' and a.host_id in (' + ','.join('?' for _ in allowed_hosts) + ') '
            job = self.one('''select j.* from jobs j where j.state='queued' and not exists
              (select 1 from jobs r where r.agent_id=j.agent_id and r.state='running')
              ''' + (" and j.agent_id='Butler' " if butler_only else '') +
              (' and exists(select 1 from agents a where a.id=j.agent_id ' + host_filter +
               (" and (a.host_id!='mac' or j.agent_id='Butler') " if mac_butler_only else '') + ') ') + '''
              order by case when j.kind='restart_probe' then -1 when j.agent_id='Butler' then 0
                 when j.kind in ('maintenance_review','maintenance_build','corporate','corporate_nudge') then 1
                 else 2 end,j.created limit 1''', tuple(allowed_hosts or []))
            if not job:
                return None
            self.execute("update jobs set state='running',attempts=attempts+1,started=? where id=?", (time.time(), job['id']))
            self.execute("update agents set state='running',error=null,last_activity=? where id=?", (time.time(), job['agent_id']))
            return self.one('select * from jobs where id=?', (job['id'],))

    def recover(self):
        from .maintenance import Maintenance
        with self.tx():
            interrupted = self.rows("select j.*,a.engine from jobs j join agents a on a.id=j.agent_id where j.state='running'")
            for job in interrupted:
                state = 'queued' if job['attempts'] < 3 and job['kind'] != 'corporate' and job['engine'] not in {'opencode', 'claude'} else 'failed'
                warning = '\n[Runtime recovery: previous attempt interrupted. Inspect durable state and files before repeating side effects.]'
                self.execute('update jobs set state=?,body=body||?,error=? where id=?',
                             (state, warning, 'Service restarted during execution', job['id']))
                if job['engine'] in {'opencode', 'claude'}:
                    self.event(job['engine'] + '.outcome_unknown', {'job_id': job['id'], 'thread_id': self.one(
                        'select thread_id from agents where id=?', (job['agent_id'],))['thread_id']}, job['agent_id'], job['project_id'])
                    self.enqueue('ProjectMaster', f"{job['engine']} job {job['id']} interrupted; outcome unknown. Inspect durable session and files before an authorized retry. No automatic replay.",
                                 job['project_id'], 'failure', 'job-failure:' + job['id'])
                if job['kind'] == 'corporate':
                    self.corporate_result(job, 'Interrupted by coordinator restart. Verify prior effects before reissuing.')
                if state == 'failed' and job['kind'] in {'maintenance_build', 'maintenance_review'}:
                    Maintenance(self).stalled(job, 'Maintenance recovery exhausted its retries.')
            self.execute("update agents set state='idle' where state='running'")
            self.execute("update outbox set state='uncertain',error='Restart during send; verify Telegram before resending' where state='sending'")
            self.event('runtime.recovered', {'interrupted_jobs': len(interrupted)})

    def recover_host(self, host_id):
        """After closing the old transport, recover only that host's interrupted claims."""
        from .maintenance import Maintenance
        with self.tx():
            jobs = self.rows("""select j.*,a.engine from jobs j join agents a on a.id=j.agent_id
                                where j.state='running' and a.host_id=?""", (host_id,))
            for job in jobs:
                state = 'queued' if job['attempts'] < 3 and job['kind'] != 'corporate' and job['engine'] not in {'opencode', 'claude'} else 'failed'
                warning = '\n[Runtime recovery: previous attempt interrupted by host disconnection. Inspect durable state and files before repeating side effects.]'
                self.execute('update jobs set state=?,body=body||?,turn_id=null,error=?,finished=? where id=?',
                             (state, warning, 'Execution host disconnected', time.time() if state == 'failed' else None, job['id']))
                self.execute('update agents set state=?,error=? where id=?',
                             ('idle' if state == 'queued' else 'error', None if state == 'queued' else 'Host interruption retry limit reached', job['agent_id']))
                if state == 'failed':
                    if job['kind'] == 'corporate':
                        self.corporate_result(job, 'Execution host disconnected. Verify prior effects before reissuing.')
                    elif job['kind'] in {'maintenance_build', 'maintenance_review'}:
                        Maintenance(self).stalled(job, 'Maintenance execution host disconnected repeatedly.')
                    elif job['engine'] in {'opencode', 'claude'}:
                        self.enqueue('ProjectMaster', f"{job['engine']} job {job['id']} interrupted; outcome unknown. Inspect durable session and files before an authorized retry. No automatic replay.",
                                     job['project_id'], 'failure', 'job-failure:' + job['id'])
                    else:
                        self.enqueue('ProjectMaster', f'Agent {job["agent_id"]} job {job["id"]} reached the host interruption retry limit. '
                                 'Inspect durable state and escalate through Butler if recovery needs human input.',
                                 job['project_id'], 'failure', 'job-failure:' + job['id'])
            if jobs:
                self.event('host.jobs_recovered', {'host_id': host_id, 'interrupted_jobs': len(jobs)})

    def snapshot(self, project_id=None):
        where, args = (' where project_id=?', (project_id,)) if project_id else ('', ())
        return {
            'root': str(self.root),
            'hosts': self.meta('execution_hosts', {}),
            'default_project_host': self.meta('default_project_host', 'mac'),
            'projects': self.rows('select * from projects order by created'),
            'agents': self.rows('select * from agents order by id'),
            'tickets': self.rows('select * from tickets' + where + ' order by created', args),
            'questions': self.rows('select * from questions' + where + ' order by created', args),
            'messages': list(reversed(self.rows('select * from messages' + where + ' order by id desc limit 120', args))),
            'jobs': self.rows('select id,agent_id,project_id,kind,state,attempts,turn_id,created,started,finished,error from jobs order by created desc limit 100'),
            'outbox': self.rows('select * from outbox order by created desc limit 60'),
            'events': self.rows('select * from events order by id desc limit 60'),
            'documents': self.rows('select project_id,path,version,author,updated from documents' + where + ' order by path', args),
            'now': time.time(),
        }
