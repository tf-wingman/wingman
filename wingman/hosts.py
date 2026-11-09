"""SSH execution hosts. Central state never leaves the coordinator's SQLite connection."""
from dataclasses import dataclass
import asyncio
import contextlib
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
    opencode_bin: str = 'opencode'
    claude_enabled: bool = False
    claude_bin: str = 'claude'
    account: str | None = None
    alternates: tuple[str, ...] = ()
    known_hosts_file: str | None = None

    def __post_init__(self):
        if not re.fullmatch(r'[a-z][a-z0-9-]*', self.id) or not self.root.startswith('/') or self.capacity < 1:
            raise ValueError('Invalid execution host')
        object.__setattr__(self, 'alternates', tuple(self.alternates))
        for target in self.targets:
            if target.startswith('-') or not re.fullmatch(r'[\w.@:-]+', target):
                raise ValueError('Invalid SSH target')
            if self.account and target.split('@', 1)[0] != self.account:
                raise ValueError('SSH target must use the authorized account')
        if self.account and not re.fullmatch(r'[a-z_][a-z0-9_-]*', self.account):
            raise ValueError('Invalid authorized account')
        if self.alternates and not self.ssh_target:
            raise ValueError('SSH alternates require a primary target')
        if self.ssh_target and not self.launcher.startswith('/'):
            raise ValueError('Remote launcher must be an absolute path')

    def workspace(self, project_id=None):
        return posixpath.join(self.root, project_id) if project_id else self.root

    @property
    def targets(self):
        return (self.ssh_target, *self.alternates) if self.ssh_target else ()

    def command(self, mode='serve', target=None, *, slot=None):
        remote = [self.python, self.launcher, mode, '--root', self.root, '--codex', self.codex_bin]
        if mode == 'claude':
            if self.claude_enabled is not True:
                raise ValueError('Claude Code is disabled on this host')
            remote += ['--claude', self.claude_bin]
        if mode == 'opencode':
            remote += ['--opencode', self.opencode_bin]
        if self.account:
            remote += ['--account', self.account]
        if slot:
            remote += ['--slot', slot]
        args = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                '-o', 'ConnectTimeout=60', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4',
                '-o', 'ForwardAgent=no', '-o', 'ClearAllForwardings=yes']
        if self.known_hosts_file:
            args += ['-o', 'UserKnownHostsFile=' + self.known_hosts_file, '-o', 'GlobalKnownHostsFile=/dev/null']
        target = target or self.ssh_target
        if target not in self.targets:
            raise ValueError('Unknown SSH endpoint')
        return args + [target, shlex.join(remote)]

    async def sync(self, store, project_id=None, *, target=None):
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
        proc = await asyncio.create_subprocess_exec(*self.command('sync', target), stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(json.dumps({'files': files}).encode()), 90)
        except TimeoutError:
            raise RuntimeError(f'{self.id} document sync timed out after 90 seconds') from None
        finally:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await asyncio.wait_for(proc.wait(), 8)
        if proc.returncode:
            raise RuntimeError(f'{self.id} document sync failed: {err.decode(errors="replace")[-1000:]}')
        return json.loads(out)
