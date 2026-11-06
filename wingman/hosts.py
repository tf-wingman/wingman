"""SSH execution hosts. Central state never leaves the coordinator's SQLite connection."""
from dataclasses import dataclass
import asyncio
import json
import posixpath
import re
import shlex


@dataclass(frozen=True)
class Host:
    id: str
    root: str
    capacity: int
    ssh_target: str | None = None
    python: str = 'python3'
    launcher: str = ''
    codex_bin: str = 'codex'

    def __post_init__(self):
        if not re.fullmatch(r'[a-z][a-z0-9-]*', self.id) or not self.root.startswith('/') or self.capacity < 1:
            raise ValueError('Invalid execution host')
        if self.ssh_target and (self.ssh_target.startswith('-') or not re.fullmatch(r'[\w.@:-]+', self.ssh_target)):
            raise ValueError('Invalid SSH target')
        if self.ssh_target and not self.launcher.startswith('/'):
            raise ValueError('Remote launcher must be an absolute path')

    def workspace(self, project_id=None):
        return posixpath.join(self.root, project_id) if project_id else self.root

    def command(self, mode='serve'):
        remote = [self.python, self.launcher, mode, '--root', self.root, '--codex', self.codex_bin]
        return ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                '-o', 'ConnectTimeout=5', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=2',
                self.ssh_target, shlex.join(remote)]

    async def sync(self, store, project_id=None):
        if not self.ssh_target:
            return
        files = []
        if project_id:
            for row in store.rows('select path,content from documents where project_id=?', (project_id,)):
                files.append({'path': project_id + '/' + row['path'], 'content': row['content']})
        for room in ['Room1', 'Room2']:
            path = store.root / 'Communication' / room / 'messages.md'
            if path.exists():
                files.append({'path': f'Communication/{room}/messages.md', 'content': path.read_text()})
        proc = await asyncio.create_subprocess_exec(*self.command('sync'), stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(json.dumps({'files': files}).encode()), 20)
        except BaseException:
            proc.kill()
            await proc.wait()
            raise
        if proc.returncode:
            raise RuntimeError(f'{self.id} document sync failed: {err.decode(errors="replace")[-1000:]}')
        return json.loads(out)
