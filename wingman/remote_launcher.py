"""Standalone standard-library SSH runner. No Telegram token or controller DB is deployed."""
import argparse
import asyncio
import base64
import contextlib
import fcntl
import json
import os
import pwd
from pathlib import Path, PurePosixPath
import re
import signal
import subprocess
import sys
import tomllib
import stat


MAX_SOURCE_BYTES = 12 * 1024 * 1024
GENERATED = {'.venv', '__pycache__', '.pytest_cache', '.ruff_cache', '.mypy_cache', 'node_modules'}
EMPTY_SANDBOX_MARKERS = {'.git', '.codex', '.agents', '.aws'}


def source_path(name):
    path = PurePosixPath(name)
    if (path.is_absolute() or not path.parts or str(path) != name or '..' in path.parts
            or any(c in name for c in '\0\n\r\t\\')
            or name == 'wingman/audio-activation.json'
            or any(p in GENERATED or p.lower() in {'.git', '.ssh', '.codex', '.aws', '.local', '.workspace',
                   '.git-credentials', '.npmrc', '.pypirc', '.netrc', 'auth.json', 'runtime', '.runtime', 'secrets',
                   'projecttracker', 'communication'}
                   or p.lower().startswith('.secret')
                   or (p.startswith('.env') and p not in {'.env.example', '.envrc.example'})
                   or (p.startswith('hosts.') and p.endswith('.json') and p != 'hosts.example.json')
                   or p.lower().endswith(('.pem', '.key', '.p12', '.pfx', '.sqlite', '.sqlite3', '.db',
                                          '.db-wal', '.db-shm', '.db-journal', '.log'))
                   for p in path.parts)):
        raise ValueError('Unsafe or private source path in maintenance artifact')
    return path


def decode_source(files):
    if not isinstance(files, dict) or not files or len(files) > 1500:
        raise ValueError('Invalid maintenance source file count')
    total, records = 0, []
    for name, entry in sorted(files.items()):
        path = source_path(name)
        mode, encoded = entry
        if mode not in (0o644, 0o755):
            raise ValueError('Unsupported maintenance file mode')
        data = base64.b64decode(encoded, validate=True)
        total += len(data)
        if total > MAX_SOURCE_BYTES:
            raise ValueError('Maintenance source exceeds the size limit')
        records.append((path, mode, data))
    return records


def capture_source(root, *, worktree=False):
    files, size = {}, 0
    if not root.is_dir() or root.is_symlink():
        raise ValueError('Missing or redirected maintenance source')
    def fail(exc):
        raise exc
    for folder, dirs, names, dir_fd in os.fwalk(root, follow_symlinks=False, onerror=fail):
        parent = Path(folder)
        dirs[:] = sorted(d for d in dirs if d not in GENERATED)
        for d in dirs[:]:
            if parent == root and d in EMPTY_SANDBOX_MARKERS:
                marker = os.open(d, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=dir_fd)
                try:
                    if not os.listdir(marker):
                        dirs.remove(d)
                        continue
                finally:
                    os.close(marker)
            source_path((parent / d).relative_to(root).as_posix())
            if stat.S_ISLNK(os.stat(d, dir_fd=dir_fd, follow_symlinks=False).st_mode):
                raise ValueError('Maintenance source cannot contain symlinks')
        for name in names:
            file = parent / name
            rel = file.relative_to(root).as_posix()
            if name == '.DS_Store' or (worktree and parent == root and name == '.git'):
                continue
            source_path(rel)
            info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('Maintenance source must contain only regular, unlinked files')
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd), 'rb') as stream:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or opened.st_ino != info.st_ino:
                    raise ValueError('Maintenance source changed during collection')
                data = stream.read(MAX_SOURCE_BYTES + 1 - size)
            size += len(data)
            if size > MAX_SOURCE_BYTES or len(files) >= 1500:
                raise ValueError('Maintenance source exceeds its limits')
            files[rel] = [0o755 if info.st_mode & 0o111 else 0o644, base64.b64encode(data).decode()]
    decode_source(files)
    return files


def maintenance_path(root, slot):
    if not slot or not re.fullmatch(r'job-[a-f0-9]{12}-[1-9][0-9]*', slot):
        raise ValueError('Invalid maintenance slot')
    result = root / '.wingman-maintenance' / slot
    if result.resolve() != result:
        raise ValueError('Maintenance slot redirects outside its expected path')
    return result


def stage_maintenance(root, slot, payload):
    task = maintenance_path(root, slot)
    source = task / ('main' if payload.get('feature') else 'source')
    sources = [(source, decode_source(payload['source']))]
    if 'baseline' in payload:
        sources.append((task / 'baseline', decode_source(payload['baseline'])))
    task.mkdir(mode=0o700, parents=True, exist_ok=False)
    (task / 'scratch').mkdir(mode=0o700)
    for base, records in sources:
        base.mkdir(mode=0o700)
        for path, mode, data in records:
            file = base / path
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open('xb') as stream:
                stream.write(data)
            file.chmod(mode)
    if payload.get('feature'):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null')
        for args in [('init', '--quiet', '--initial-branch=main', '--template='),
                     ('config', '--local', 'user.name', 'Wingman Maintenance'),
                     ('config', '--local', 'user.email', 'maintenance@wingman.invalid'),
                     ('config', '--local', 'core.hooksPath', '/dev/null'),
                     ('add', '--force', '--all'),
                     ('commit', '--quiet', '-m', 'Stage Wingman maintenance baseline')]:
            subprocess.run(['git', '-C', str(source), *args], env=env, check=True,
                           stdout=subprocess.DEVNULL, timeout=15)
    if 'startup_probe' in payload:
        (task / 'check-startup.py').write_text(payload['startup_probe'])
    return {'staged': True}


def collect_maintenance(root, slot, *, feature=False):
    task = maintenance_path(root, slot)
    if not feature:
        return capture_source(task / 'source')
    checkout = task / 'a01-change'
    marker = checkout / '.git'
    if checkout.is_symlink() or marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 4096:
        raise ValueError('Maintenance source must be in the manager-created a01-change worktree')
    if marker.read_text().strip() != f'gitdir: {task}/main/.git/worktrees/a01-change':
        raise ValueError('Maintenance source has an unexpected worktree registration')
    return capture_source(checkout, worktree=True)


def verify_workspace(root, account):
    if not account:
        return
    owner = pwd.getpwuid(os.geteuid())
    boundary = Path(owner.pw_dir) / 'workspace'
    if owner.pw_name != account:
        raise PermissionError('Wingman is running as an unauthorized account')
    if boundary.resolve() != boundary or not root.resolve().is_relative_to(boundary):
        raise PermissionError('Wingman execution must remain inside the account workspace')


def sync_files(root, payload):
    paths = []
    # Validate the complete batch before writing any file.
    for item in payload['files']:
        rel = PurePosixPath(item['path'])
        parts = rel.parts
        room = str(rel) in {'Communication/Room1/messages.md', 'Communication/Room2/messages.md'}
        directive = (len(parts) >= 3 and re.fullmatch(r'[a-z][a-z0-9-]{1,47}', parts[0])
                     and parts[1] == 'DIRECTIVES' and str(rel).endswith('.md'))
        dest = (root / str(rel)).resolve()
        if rel.is_absolute() or '..' in parts or not (room or directive) or not dest.is_relative_to(root):
            raise ValueError('Invalid mirror path')
        paths.append((dest, item['content']))
    for dest, content in paths:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or dest.read_text() != content:
            temp = dest.with_suffix('.md.tmp')
            temp.write_text(content)
            temp.replace(dest)
    return {'mirrored': len(paths)}


async def serve(root, codex):
    state = root / 'ProjectTracker'
    state.mkdir(parents=True, exist_ok=True)
    lock = (state / 'codex-ssh.lock').open('a+')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    args = [codex, 'app-server', '--listen', 'stdio://']
    config = Path.home() / '.codex/config.toml'
    if config.exists():
        values = tomllib.loads(config.read_text())
        for section in ['mcp_servers', 'plugins']:
            for name in values.get(section, {}):
                args += ['-c', f'{section}.{name}.enabled=false']
    args += ['-c', 'web_search="live"']
    env = dict(os.environ)
    env.pop('TELEGRAM_BOT_TOKEN', None)
    proc = await asyncio.create_subprocess_exec(*args, cwd=root, env=env, start_new_session=True,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=None, limit=32 * 1024 * 1024)
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=32 * 1024 * 1024)
    transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    stop = asyncio.Event()
    for sig in [signal.SIGTERM, signal.SIGHUP, signal.SIGINT]:
        loop.add_signal_handler(sig, stop.set)

    async def upstream():
        while chunk := await reader.read(65536):
            proc.stdin.write(chunk)
            await proc.stdin.drain()

    async def downstream():
        while line := await proc.stdout.readline():
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    tasks = [asyncio.create_task(upstream()), asyncio.create_task(downstream()), asyncio.create_task(stop.wait())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        transport.close()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), 6)
            except asyncio.TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        lock.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['serve', 'opencode', 'claude', 'sync', 'probe', 'maintenance-stage', 'maintenance-collect',
                                    'maintenance-collect-feature'])
    p.add_argument('--root', required=True)
    p.add_argument('--codex', default='codex')
    p.add_argument('--opencode', default='opencode')
    p.add_argument('--claude', default='claude')
    p.add_argument('--account')
    p.add_argument('--slot')
    a = p.parse_args()
    root = Path(a.root).expanduser().resolve()
    verify_workspace(root, a.account)
    if a.mode == 'probe':
        print(json.dumps({'account': pwd.getpwuid(os.geteuid()).pw_name, 'threads': os.cpu_count()}))
        return
    if a.mode == 'maintenance-stage':
        print(json.dumps(stage_maintenance(root, a.slot, json.load(sys.stdin))))
        return
    if a.mode in {'maintenance-collect', 'maintenance-collect-feature'}:
        print(json.dumps(collect_maintenance(root, a.slot, feature=a.mode.endswith('-feature'))))
        return
    root.mkdir(parents=True, exist_ok=True)
    if a.mode == 'claude':
        if __package__:
            from .claude_worker import serve as serve_claude
        else:
            from claude_worker import serve as serve_claude
        asyncio.run(serve_claude(root, a.claude))
    elif a.mode == 'opencode':
        if __package__:
            from .opencode_worker import serve as serve_opencode
        else:
            from opencode_worker import serve as serve_opencode
        asyncio.run(serve_opencode(root, a.opencode))
    elif a.mode == 'sync':
        state = root / 'ProjectTracker'
        state.mkdir(parents=True, exist_ok=True)
        with (state / 'mirror.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            print(json.dumps(sync_files(root, json.load(sys.stdin))))
    else:
        asyncio.run(serve(root, a.codex))


if __name__ == '__main__':
    main()
