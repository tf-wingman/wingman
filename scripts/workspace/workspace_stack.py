"""Run a local feature stack with its own state, port, and dependencies."""

from contextlib import contextmanager, suppress
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener


RUNNER = Path(__file__).resolve()
OPENER = build_opener(ProxyHandler({}))


class DevelopmentStack:
    def __init__(self, root, checkout):
        self.checkout = checkout
        self.directory = root / '.workspace' / 'stacks' / checkout.name
        if self.directory.resolve() != self.directory:
            raise ValueError('Feature stack directory must stay inside the workspace')
        self.port = 4600 if checkout.name == 'main' else 4600 + int(checkout.name[1:3])
        self.url = f'http://127.0.0.1:{self.port}'
        self.pidfile = self.directory / 'pid'

    @contextmanager
    def lock(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.directory / 'stack.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield None
            else:
                yield lock

    def pid(self):
        if not self.directory.exists():
            return None
        with self.lock() as lock:
            if lock is not None:
                return None
            pid = int(self.pidfile.read_text())
            command = subprocess.run(['ps', '-ww', '-p', str(pid), '-o', 'args='],
                                     capture_output=True, text=True).stdout
            if f'{RUNNER} {self.checkout} {self.directory} {self.port}' not in command:
                with self.lock() as remaining:
                    if remaining is not None:
                        return None
                raise ValueError(f'Cannot identify the process holding {self.checkout.name} stack lock')
            return pid

    def healthy(self):
        try:
            with OPENER.open(self.url + '/api/state', timeout=1) as response:
                return json.load(response).get('root') == str(self.directory / 'state')
        except (OSError, ValueError):
            return False

    def status(self):
        pid = self.pid()
        state = 'stopped' if pid is None else 'ready' if self.healthy() else 'unhealthy'
        print(f'{self.checkout.name}: {state} ({self.url}/)' + (f', PID {pid}' if pid else ''))

    def prepare(self):
        env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(self.directory / 'venv'))
        subprocess.run(['uv', 'sync', '--locked', '--no-dev', '--no-install-project',
                        '--project', str(self.checkout)], cwd=self.checkout, env=env, check=True)

    def start(self):
        with self.lock() as lock:
            if lock is not None:
                with socket.socket() as listener:
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    try:
                        listener.bind(('127.0.0.1', self.port))
                    except OSError as exc:
                        raise ValueError(f'Development port {self.port} is unavailable') from exc
                self.prepare()
                env = {key: os.environ[key] for key in ('PATH', 'HOME', 'LANG') if key in os.environ}
                with (self.directory / 'stack.log').open('ab') as log:
                    child = subprocess.Popen([str(self.directory / 'venv/bin/python'), '-I', str(RUNNER),
                                              str(self.checkout), str(self.directory), str(self.port)],
                                             cwd=self.checkout, env=env, stdin=subprocess.DEVNULL,
                                             stdout=log, stderr=log, start_new_session=True,
                                             pass_fds=(lock.fileno(),))
                try:
                    self.pidfile.write_text(str(child.pid))
                except OSError:
                    child.terminate()
                    raise
        deadline = time.monotonic() + 20
        while self.pid() is not None and time.monotonic() < deadline:
            if self.healthy():
                self.status()
                return
            time.sleep(.2)
        raise ValueError(f'{self.checkout.name} did not become ready. See {self.directory / "stack.log"}')

    def stop(self):
        pid = self.pid()
        if pid is not None:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 20
            while self.pid() is not None:
                if time.monotonic() >= deadline:
                    raise ValueError(f'{self.checkout.name} did not stop. See {self.directory / "stack.log"}')
                time.sleep(.2)
        self.status()

    def archive(self):
        if self.directory.exists():
            self.directory.rename(self.directory.with_name(f'{self.directory.name}.closed-{time.time_ns()}'))


def run_feature(checkout, directory, port):
    sys.path.insert(0, checkout)
    import uvicorn
    from wingman.app import create_app
    from wingman.config import Config
    from wingman.hosts import Host

    root = Path(directory)
    config = Config(root=root / 'state', agents=False, telegram=False,
                    hosts={'mac': Host('mac', str(root / 'projects'), 1)})
    uvicorn.run(create_app(config), host='127.0.0.1', port=int(port), log_level='info')


if __name__ == '__main__':
    run_feature(*sys.argv[1:])
