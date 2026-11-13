"""Manage a local Python service using explicit instance and supervisor paths."""
import argparse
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


def runtime_environment():
    return {'PATH': os.environ['PATH'], 'PYTHONUNBUFFERED': '1'}


def launchd_configuration(source, python, module, label, config_file, logs):
    return {'Label': label, 'WorkingDirectory': str(source),
            'ProgramArguments': [str(python), '-m', module, '--config', str(config_file)],
            'EnvironmentVariables': runtime_environment(),
            'RunAtLoad': True, 'KeepAlive': True, 'ThrottleInterval': 5,
            'StandardOutPath': str(logs / f'{label}.log'),
            'StandardErrorPath': str(logs / f'{label}-error.log')}


def install_launchd(source, python, module, label, config_file, logs, directory):
    content = plistlib.dumps(launchd_configuration(source, python, module, label, config_file, logs))
    directory.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    path = directory / f'{label}.plist'
    path.write_bytes(content)
    path.chmod(0o600)
    return path


def systemd_configuration(source, python, module, label, config_file, logs):
    return '\n'.join([
        '[Unit]', 'Description=Wingman service', 'After=network-online.target',
        '[Service]', 'Type=simple', 'WorkingDirectory=' + str(source).replace('%', '%%'),
        'ExecStart=' + ' '.join(unit_quote(part) for part in [python, '-m', module, '--config', config_file]),
        *['Environment=' + unit_quote(key + '=' + value) for key, value in runtime_environment().items()],
        'StandardOutput=append:' + str(logs / f'{label}.log').replace('%', '%%'),
        'StandardError=append:' + str(logs / f'{label}-error.log').replace('%', '%%'),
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
    parser.add_argument('--config', type=Path, help='Required instance configuration for start/restart')
    parser.add_argument('--unit-dir', type=Path, help='Explicit launchd or systemd user definition directory')
    parser.add_argument('--label')
    parser.add_argument('--python', type=Path, default=Path(sys.executable))
    args = parser.parse_args()
    source, python = args.source.expanduser().resolve(), args.python.expanduser().absolute()
    label = args.label or ('io.wingman.node' if args.module == 'wingman' else 'io.wingman.tasks')
    if not re.fullmatch(r'[a-zA-Z0-9.-]+', label):
        parser.error('Invalid service label')
    config = None
    if args.action in {'start', 'restart'}:
        if not args.config or not args.unit_dir:
            parser.error('--config and --unit-dir are required for start/restart')
        if not python.is_file():
            parser.error('Selected Python executable is missing; prepare the environment first')
        args.config = args.config.expanduser().resolve()
        args.unit_dir = args.unit_dir.expanduser().resolve()
        sys.path.insert(0, str(source))
        try:
            if args.module == 'wingman':
                from wingman.node_config import NodeConfig
                config = NodeConfig.load(args.config)
            else:
                from wingman_tasks.config import TasksConfig
                config = TasksConfig.load(args.config)
        except (ImportError, ValueError) as exc:
            parser.error(str(exc))
    if platform.system() == 'Darwin':
        domain = f'gui/{os.getuid()}'
        target = f'{domain}/{label}'
        current = subprocess.run(['launchctl', 'print', target], capture_output=True, text=True)
        loaded = current.returncode == 0
        if args.action == 'status':
            print(f'{label}: ' + ('registered' if loaded else 'not registered'))
            return 0 if loaded else 1
        if config:
            path = install_launchd(source, python, args.module, label, args.config, config.logs, args.unit_dir)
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
        if config:
            args.unit_dir.mkdir(parents=True, exist_ok=True)
            config.logs.mkdir(parents=True, exist_ok=True)
            (args.unit_dir / unit).write_text(systemd_configuration(source, python, args.module, label, args.config, config.logs))
            subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
            subprocess.run(['systemctl', '--user', 'enable', unit], check=True)
        if args.action == 'status':
            return subprocess.run(['systemctl', '--user', 'status', unit, '--no-pager']).returncode
        subprocess.run(['systemctl', '--user', args.action, unit], check=True)
    else:
        parser.error('Service installation supports macOS and Linux')
    print(f'{label}: {args.action} requested; verify the configured HTTP health endpoint')
    return 0


if __name__ == '__main__':
    sys.exit(main())
