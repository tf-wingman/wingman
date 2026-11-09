"""Isolated review and trusted publication for Wingman changes."""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from .remote_launcher import collect_maintenance, decode_source, stage_maintenance
from .settings import PROPOSAL, validate_settings
from .store import dumps, uid

MAINTAINERS = {'Seeker', 'Hunter'}
PRIVATE_KIND = {'maintenance_build', 'maintenance_review', 'maintenance_notice'}
STARTUP_PROBE = '''\
import asyncio
import json
import os
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

signal.alarm(10)
sys.dont_write_bytecode = True

source = Path(__file__).parent / 'source'
sys.path.insert(0, str(source))
with TemporaryDirectory(dir=Path(__file__).parent / 'scratch') as temporary:
    state = Path(temporary)
    hosts = state / 'hosts.json'
    hosts.write_text(json.dumps({'hosts': {'mac': {'root': str(state / 'projects'), 'capacity': 1}}}))
    os.environ.update(WINGMAN_ROOT=temporary, WINGMAN_HOSTS_FILE=str(hosts),
                      WINGMAN_DEFAULT_PROJECT_HOST='mac', WINGMAN_AGENTS='0', WINGMAN_TELEGRAM='0')
    from wingman.app import create_app
    app = create_app()
    async def boot():
        async with app.router.lifespan_context(app):
            health = next(route.endpoint for route in app.routes if route.path == '/health')
            assert (await health())['service'] == 'wingman-newman'
    asyncio.run(boot())
signal.alarm(0)
print('wingman-startup-ok')
'''
SECRET = re.compile(rb'\d{8,12}:[A-Za-z0-9_-]{30,}|-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|'
                    rb'(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{20,}|\b(?:AKIA|ASIA)[0-9A-Z]{16}|'
                    rb'\bxox[baprs]-[A-Za-z0-9-]{16,}|\b(?:rk|pk)_live_[A-Za-z0-9]{16,}|'
                    rb'(?:https?|postgres(?:ql)?|mysql|redis)://[^/\s:@]+:[^/\s@]+@')
SCHEMA = """
create table if not exists maintenance_tasks(
 id text primary key, source_job text unique not null references jobs(id),
 request text not null, brief text not null, state text not null,
 base text, revision integer not null default 0, commit_sha text,
 error text, retry_at real, created real not null, updated real not null
);
create table if not exists maintenance_revisions(
 task_id text not null references maintenance_tasks(id), number integer not null,
 digest text not null, artifact text not null, summary text not null,
 decision text, evidence text, created real not null,
 primary key(task_id,number)
);
create table if not exists maintenance_jobs(
 job_id text primary key references jobs(id), task_id text not null references maintenance_tasks(id),
 revision integer not null
);
create table if not exists maintenance_messages(
 id integer primary key autoincrement, task_id text not null references maintenance_tasks(id),
 author text not null, body text not null, created real not null
);
create table if not exists maintenance_checks(
 job_id text not null references jobs(id), attempt integer not null,
 item_id text not null, exit_code integer not null,
 primary key(job_id,attempt,item_id)
);
"""


def sealed_digest(base, artifact):
    decode_source(artifact)
    return hashlib.sha256((base + '\n' + json.dumps(artifact, sort_keys=True, separators=(',', ':'))).encode()).hexdigest()


def split_proposal(artifact, host_ids):
    source = {path: value for path, value in artifact.items() if path != PROPOSAL}
    if PROPOSAL not in artifact:
        return source, {}
    _, encoded = artifact[PROPOSAL]
    return source, validate_settings(json.loads(base64.b64decode(encoded, validate=True)), host_ids)


def queue_restart(directory, task_id, base, commit):
    request = {'task_id': task_id, 'base': base, 'commit': commit}
    path = directory / 'request.json'
    for record in (path, directory / 'result.json'):
        if record.exists():
            existing = json.loads(record.read_text())
            if all(existing.get(key) == value for key, value in request.items()):
                return
    if path.exists():
        raise RuntimeError('Another approved revision is waiting for deployment')
    with tempfile.NamedTemporaryFile(mode='w', dir=directory, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(request, stream)
    temporary.replace(path)


class PublishConflict(RuntimeError):
    pass


class GitPublisher:
    def __init__(self, repo):
        self.repo = Path(repo).resolve()

    async def git(self, *args, data=None, index=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env['GIT_TERMINAL_PROMPT'] = '0'
        env['GIT_OPTIONAL_LOCKS'] = '0'
        if index:
            env['GIT_INDEX_FILE'] = str(index)
        process = await asyncio.create_subprocess_exec(
            'git', '-C', str(self.repo), '-c', 'core.hooksPath=/dev/null', *args,
            env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True)
        try:
            out, _ = await asyncio.wait_for(process.communicate(data), 35)
        except BaseException:
            if process.returncode is None:
                import signal
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            await process.wait()
            raise
        if process.returncode:
            # Git errors can contain private remote URLs; do not relay stderr to agents.
            raise RuntimeError(f'Git {args[0]} failed ({process.returncode})')
        return out

    async def upstream(self):
        await self.git('fetch', '--no-tags', 'origin', 'refs/heads/main')
        return (await self.git('rev-parse', '--verify', 'FETCH_HEAD^{commit}')).decode().strip()

    async def remote_head(self):
        raw = (await self.git('ls-remote', '--exit-code', 'origin', 'refs/heads/main')).decode().split()
        if len(raw) != 2 or raw[1] != 'refs/heads/main':
            raise RuntimeError('Unexpected remote main response')
        return raw[0]

    async def source(self, commit):
        if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
            raise ValueError('Expected a full baseline commit ID')
        artifact = {}
        entries = (await self.git('ls-tree', '-rz', commit)).split(b'\0')
        for raw in entries:
            if not raw:
                continue
            header, name = raw.split(b'\t', 1)
            mode, kind, oid = header.decode().split()
            if kind != 'blob' or mode not in {'100644', '100755'}:
                raise ValueError('Only regular files may enter a maintenance checkout')
            data = await self.git('cat-file', 'blob', oid)
            artifact[name.decode()] = [int(mode[-3:], 8), base64.b64encode(data).decode()]
        decode_source(artifact)
        return artifact

    def audit(self, artifact, config):
        private = [value.encode() for value in (config.token, getattr(config, 'openai_api_key', ''),
                   getattr(config, 'username', ''), getattr(config, 'openai_credential_file', '')) if value]
        for host in config.hosts.values():
            private.extend(x.encode() for x in (host.root, host.launcher, host.known_hosts_file) if x)
            for target in host.targets:
                private.extend((target.encode(), target.rsplit('@', 1)[-1].encode()))
        for path, _, data in decode_source(artifact):
            if (SECRET.search(data) or any(s in data for s in private if len(s) > 6)
                    or re.search(r'(?:password|credentials|api[_-]?key)', path.name, re.I)
                    or path.name.endswith(('.local', '.local.json', '.sqlite3-wal', '.sqlite3-shm'))):
                raise ValueError(f'Private material detected in maintenance file {path}')

    async def commit(self, base, artifact, task_id, *, settings_only_ok=False):
        records = decode_source(artifact)
        # Only the sealed file bytes enter Git. The agent's workspace is never a Git repository.
        with tempfile.TemporaryDirectory(prefix='wm-git-index-') as tmp:
            index = Path(tmp) / 'index'
            await self.git('read-tree', '--empty', index=index)
            entries = []
            for path, mode, data in records:
                oid = (await self.git('hash-object', '-w', '--stdin', data=data)).strip()
                entries.append(f'{0o100000 | mode:o} '.encode() + oid + b'\t' + str(path).encode() + b'\0')
            await self.git('update-index', '-z', '--index-info', data=b''.join(entries), index=index)
            tree = (await self.git('write-tree', index=index)).decode().strip()
        baseline = (await self.git('rev-parse', base + '^{tree}')).decode().strip()
        if tree == baseline and not settings_only_ok:
            raise ValueError('No code or configuration changes to publish')
        return (await self.git('commit-tree', tree, '-p', base, '-m',
                               f'Apply Hunter-reviewed Wingman maintenance ({task_id})')).decode().strip()

    async def push(self, base, commit):
        current = await self.remote_head()
        if current == commit:
            return
        if current != base:
            raise PublishConflict('Remote main advanced; a new revision and Hunter review are required')
        await self.git('push', 'origin', f'{commit}:refs/heads/main')
        if await self.remote_head() != commit:
            raise PublishConflict('Remote main no longer points at the approved commit')


class Maintenance:
    def __init__(self, store):
        self.s = store

    def board(self, task_id=None):
        s = self.s
        where, args = (' where id=?', (task_id,)) if task_id else ('', ())
        tasks = s.rows('select * from maintenance_tasks' + where + ' order by created desc limit 100', args)
        ids = [row['id'] for row in tasks]
        if not ids:
            return {'tasks': [], 'room': [], 'revisions': []}
        clause = ' where task_id in (' + ','.join('?' for _ in ids) + ')'
        return {'tasks': tasks, 'room': s.rows('select * from maintenance_messages' + clause + ' order by id desc limit 200', ids),
                'revisions': s.rows('select task_id,number,digest,summary,decision,evidence,created from maintenance_revisions'
                                    + clause + ' order by created desc limit 100', ids)}

    def active(self, actor):
        row = self.s.one("""select t.*,m.revision as job_revision,j.id as job_id,j.kind,j.attempts
            from jobs j join maintenance_jobs m on m.job_id=j.id
            join maintenance_tasks t on t.id=m.task_id where j.agent_id=? and j.state='running'""", (actor,))
        if not row:
            raise ValueError('An active maintenance job is required')
        return row

    def note(self, task_id, actor, text):
        if not isinstance(text, str) or not text.strip() or len(text) > 12000:
            raise ValueError('Provide a nonempty maintenance room message up to 12,000 characters')
        if actor not in {'Butler', 'Seeker', 'Hunter'}:
            raise ValueError('Actor is not a member of the maintenance room')
        self.s.execute('insert into maintenance_messages(task_id,author,body,created) values(?,?,?,?)',
                       (task_id, actor, text, time.time()))
        return {'task_id': task_id}

    def queue(self, task, role, revision, brief):
        job = self.s.enqueue(role, brief, kind='maintenance_build' if role == 'Seeker' else 'maintenance_review',
                             dedupe=f'maintenance:{task}:{role}:{revision}')
        self.s.execute('insert or ignore into maintenance_jobs values(?,?,?)', (job['id'], task, revision))
        return job

    def dispatch(self, source, request, brief):
        s = self.s
        if not s.meta('maintenance_enabled'):
            raise ValueError('Wingman maintenance is not configured on this coordinator')
        old = s.one('select id,state from maintenance_tasks where source_job=?', (source,))
        if old:
            return old
        now, task = time.time(), uid('M')
        s.execute('insert into maintenance_tasks(id,source_job,request,brief,state,created,updated) values(?,?,?,?,?,?,?)',
                  (task, source, request, brief, 'building', now, now))
        self.note(task, 'Butler', brief)
        self.queue(task, 'Seeker', 0, 'Implement the request in your feature worktree and submit it to Hunter.')
        return {'id': task, 'state': 'building'}

    def revision(self, task, number):
        return self.s.one('select * from maintenance_revisions where task_id=? and number=?', (task, number))

    def submit(self, current, artifact, summary):
        s = self.s
        if current['state'] != 'building' or current['revision'] != current['job_revision'] or not current['base']:
            raise ValueError('Seeker no longer owns this revision')
        number = current['revision'] + 1
        digest = sealed_digest(current['base'], artifact)
        self.note(current['id'], 'Seeker', summary)
        s.execute('insert into maintenance_revisions(task_id,number,digest,artifact,summary,created) values(?,?,?,?,?,?)',
                  (current['id'], number, digest, dumps(artifact), summary, time.time()))
        s.execute("update maintenance_tasks set state='review',revision=?,updated=?,error=null where id=?",
                  (number, time.time(), current['id']))
        self.queue(current['id'], 'Hunter', number, 'Check whether this exact revision can start Wingman, then record a verdict.')
        return {'task_id': current['id'], 'revision': number, 'digest': digest, 'state': 'review'}

    def review(self, current, digest, decision, evidence):
        s = self.s
        if current['state'] != 'review' or current['revision'] != current['job_revision']:
            raise ValueError('Hunter no longer owns this review')
        rev = self.revision(current['id'], current['revision'])
        if not rev or digest != rev['digest']:
            raise ValueError('Verdict must name the exact sealed revision digest')
        if decision not in {'approve', 'reject'}:
            raise ValueError('Choose approve or reject')
        if decision == 'approve' and not s.one("""select item_id from maintenance_checks
                where job_id=? and attempt=? and exit_code=0 limit 1""", (current['job_id'], current['attempts'])):
            raise ValueError('Run the provided Wingman startup check before signing off')
        if not isinstance(evidence, str) or len(evidence.strip()) < 20:
            raise ValueError('Record the checks you ran, results, and any findings')
        self.note(current['id'], 'Hunter', decision + ': ' + evidence)
        s.execute('update maintenance_revisions set decision=?,evidence=? where task_id=? and number=?',
                  (decision, evidence, current['id'], current['revision']))
        state = 'approved' if decision == 'approve' else 'building'
        if decision == 'reject':
            if current['revision'] < 5:
                self.queue(current['id'], 'Seeker', current['revision'],
                           'Hunter rejected the prior proposal. Address the recorded findings and submit a new revision.')
            else:
                state = 'blocked'
                self.notify(current['id'], 'Hunter found unresolved issues after five revisions. No changes were pushed.', 'review-limit')
        s.execute('update maintenance_tasks set state=?,updated=?,retry_at=null where id=?',
                  (state, time.time(), current['id']))
        return {'task_id': current['id'], 'state': state, 'digest': digest}

    def record_check(self, actor, turn_id, item):
        if actor['role'] != 'Hunter' or item.get('type') != 'commandExecution':
            return
        if not turn_id or not item.get('id') or type(item.get('exitCode')) is not int:
            return
        job = self.s.one("""select id,attempts from jobs where agent_id=? and turn_id=?
                         and state='running' and kind='maintenance_review'""", (actor['id'], turn_id))
        if job and f"/{job['id']}-{job['attempts']}/check-startup.py" in (item.get('command') or ''):
            if item['exitCode'] == 0 and 'wingman-startup-ok' not in (item.get('aggregatedOutput') or '').splitlines():
                return
            self.s.execute('insert or ignore into maintenance_checks values(?,?,?,?)',
                           (job['id'], job['attempts'], item['id'], item['exitCode']))

    def notify(self, task, message, event):
        self.s.enqueue('Butler', f'Maintenance {task}: {message}', kind='maintenance_notice',
                       dedupe=f'maintenance-notice:{task}:{event}')

    def stalled(self, job, reason):
        current = self.s.one("""select t.id,t.state,t.revision,m.revision job_revision
            from maintenance_jobs m join maintenance_tasks t on t.id=m.task_id where m.job_id=?""", (job['id'],))
        expected = 'building' if job['kind'] == 'maintenance_build' else 'review'
        if current and current['state'] == expected and current['revision'] == current['job_revision']:
            self.s.execute("update maintenance_tasks set state='blocked',error=?,updated=? where id=?",
                           (reason, time.time(), current['id']))
            self.notify(current['id'], reason + ' No changes were pushed.', job['id'])


async def workspace_io(host, slot, action, payload=None):
    if not host.ssh_target:
        root = Path(host.root).resolve()
        if action == 'stage':
            return await asyncio.to_thread(stage_maintenance, root, slot, payload)
        return await asyncio.to_thread(collect_maintenance, root, slot, feature=action == 'collect-feature')
    process = await asyncio.create_subprocess_exec(
        *host.command('maintenance-' + action, slot=slot),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(process.communicate(dumps(payload).encode() if payload else None), 30)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        lines = err.decode(errors='replace').splitlines()
        detail = lines[-1] if lines and lines[-1].startswith('ValueError: Maintenance source') else ''
        raise RuntimeError(f'Maintenance workspace {action} failed on {host.id}. {detail}'.strip())
    return json.loads(out)
