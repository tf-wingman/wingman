"""Standalone standard-library SSH runner. No Telegram token or controller DB is deployed."""
import argparse
import asyncio
import contextlib
import fcntl
import json
import os
import pwd
from pathlib import Path, PurePosixPath
import re
import signal
import sys
import tomllib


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
    p.add_argument('mode', choices=['serve', 'sync', 'probe'])
    p.add_argument('--root', required=True)
    p.add_argument('--codex', default='codex')
    p.add_argument('--account')
    a = p.parse_args()
    root = Path(a.root).expanduser().resolve()
    verify_workspace(root, a.account)
    if a.mode == 'probe':
        print(json.dumps({'account': pwd.getpwuid(os.geteuid()).pw_name, 'threads': os.cpu_count()}))
        return
    root.mkdir(parents=True, exist_ok=True)
    if a.mode == 'sync':
        state = root / 'ProjectTracker'
        state.mkdir(parents=True, exist_ok=True)
        with (state / 'mirror.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            print(json.dumps(sync_files(root, json.load(sys.stdin))))
    else:
        asyncio.run(serve(root, a.codex))


if __name__ == '__main__':
    main()
