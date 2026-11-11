"""Install a user-owned node or task service with launchd or systemd."""
import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import subprocess
import sys
import time

SOURCE = Path(__file__).resolve().parents[1]


def unit_quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def environment(source):
    path = source / '.local/service.json'
    values = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(values, dict) or any(not key.startswith('WINGMAN_') or not isinstance(value, str)
                                          for key, value in values.items()):
        raise ValueError('Local service settings must be string WINGMAN_* environment variables')
    return {'PATH': os.environ['PATH'], 'PYTHONUNBUFFERED': '1', **values}


def launchd_configuration(source, python, module, label, env):
    return {'Label': label, 'WorkingDirectory': str(source),
            'ProgramArguments': [str(python), '-m', module], 'EnvironmentVariables': env,
            'RunAtLoad': True, 'KeepAlive': True, 'ThrottleInterval': 5,
            'StandardOutPath': str(source / f'.local/{label}.log'),
            'StandardErrorPath': str(source / f'.local/{label}-error.log')}


def install_launchd(source, python, module, label, env, directory=None):
    content = plistlib.dumps(launchd_configuration(source, python, module, label, env))
    local = source / '.local'
    local.mkdir(parents=True, exist_ok=True)
    directory = directory or Path.home() / 'Library/LaunchAgents'
    directory.mkdir(parents=True, exist_ok=True)
    for path in [local / f'{label}.plist', directory / f'{label}.plist']:
        path.write_bytes(content)
        path.chmod(0o600)
    return directory / f'{label}.plist'


def systemd_configuration(source, python, module, env):
    return '\n'.join([
        '[Unit]', 'Description=Wingman service', 'After=network-online.target',
        '[Service]', 'Type=simple', 'WorkingDirectory=' + str(source).replace('%', '%%'),
        'ExecStart=' + ' '.join(unit_quote(part) for part in [python, '-m', module]),
        *['Environment=' + unit_quote(key + '=' + value) for key, value in env.items()],
        'Restart=always', 'RestartSec=5', 'TimeoutStopSec=30',
        '[Install]', 'WantedBy=default.target', '',
    ])


def wait_unloaded(target, pid, timeout=30):
    deadline = time.monotonic() + timeout
    while True:
        registered = subprocess.run(['launchctl', 'print', target], capture_output=True).returncode == 0
        alive = False
        if pid:
            try:
                os.kill(pid, 0)
                alive = True
            except ProcessLookupError:
                pass
        if not registered and not alive:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError('Previous service is still stopping; no replacement was started')
        time.sleep(.1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'stop', 'restart', 'status'])
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--module', choices=['wingman', 'wingman_tasks'], default='wingman')
    parser.add_argument('--label')
    parser.add_argument('--python', type=Path)
    args = parser.parse_args()
    source = args.source.expanduser().resolve()
    label = args.label or ('io.wingman.node' if args.module == 'wingman' else 'io.wingman.tasks')
    if not re.fullmatch(r'[a-zA-Z0-9.-]+', label):
        parser.error('Invalid service label')
    python = args.python or source / '.venv/bin/python'
    python = python.expanduser().absolute()
    if args.action in {'start', 'restart'} and not python.is_file():
        parser.error('Run uv sync first or provide --python with a managed environment interpreter')
    local = source / '.local'
    local.mkdir(parents=True, exist_ok=True)
    env = environment(source)
    if args.module == 'wingman':
        env.setdefault('WINGMAN_CONFIG', str(local / 'node.json'))
    if platform.system() == 'Darwin':
        domain = f'gui/{os.getuid()}'
        target = f'{domain}/{label}'
        current = subprocess.run(['launchctl', 'print', target], capture_output=True, text=True)
        loaded = current.returncode == 0
        if args.action == 'status':
            print(f'{label}: ' + ('running' if loaded else 'stopped'))
            return 0 if loaded else 1
        if args.action in {'start', 'restart'}:
            path = install_launchd(source, python, args.module, label, env)
        if args.action in {'stop', 'restart'} and loaded:
            match = re.search(r'^\s*pid = (\d+)\s*$', current.stdout, re.MULTILINE)
            pid = int(match[1]) if match else None
            subprocess.run(['launchctl', 'bootout', target], check=True)
            wait_unloaded(target, pid)
            loaded = False
        if args.action in {'start', 'restart'} and not loaded:
            subprocess.run(['launchctl', 'bootstrap', domain, str(path)], check=True)
    elif platform.system() == 'Linux':
        unit = label + '.service'
        if args.action in {'start', 'restart'}:
            units = Path.home() / '.config/systemd/user'
            units.mkdir(parents=True, exist_ok=True)
            (units / unit).write_text(systemd_configuration(source, python, args.module, env))
            subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
            subprocess.run(['systemctl', '--user', 'enable', unit], check=True)
        if args.action == 'status':
            return subprocess.run(['systemctl', '--user', 'status', unit, '--no-pager']).returncode
        subprocess.run(['systemctl', '--user', args.action, unit], check=True)
    else:
        parser.error('Service installation supports macOS and Linux')
    print(f'{label}: {args.action} requested; verify the HTTP health endpoint')
    return 0


if __name__ == '__main__':
    sys.exit(main())
