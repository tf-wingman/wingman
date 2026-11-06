"""Manage only Newman's launchd service, preserving all prototype services."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
LABEL = 'io.wingman.newman'
DOMAIN = f'gui/{os.getuid()}'


def loaded():
    return subprocess.run(['launchctl', 'print', f'{DOMAIN}/{LABEL}'], capture_output=True).returncode == 0


def wait_unloaded():
    deadline = time.monotonic() + 20
    while loaded():
        if time.monotonic() >= deadline:
            sys.exit('Launchd has not finished unloading Newman; no replacement was started. Retry after checking launchctl.')
        time.sleep(.1)


def wait_ready():
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen('http://127.0.0.1:4520/health', timeout=1) as reply:
                state = json.load(reply)
            if state.get('service') == 'wingman-newman' and state.get('codex_online') and state.get('telegram_online'):
                offline = [name for name, host in state.get('hosts', {}).items() if not host['online']]
                if offline:
                    print('Coordinator online; waiting for optional fleet hosts: ' + ', '.join(offline) +
                          '. Assigned work stays queued and reconnection is automatic.')
                return
            if state.get('codex_error'):
                sys.exit('Service loaded, but Codex is not ready: ' + state['codex_error'])
        except (OSError, ValueError):
            pass
        time.sleep(.25)
    sys.exit('Newman is registered with launchd but not ready yet; inspect scripts/service.py status and runtime logs.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['start', 'stop', 'restart', 'status'])
    args = parser.parse_args()
    runtime = ROOT / 'runtime'
    runtime.mkdir(exist_ok=True)
    plist = runtime / (LABEL + '.plist')
    if args.action in {'stop', 'restart'}:
        subprocess.run(['launchctl', 'bootout', f'{DOMAIN}/{LABEL}'], check=False, capture_output=True)
        # bootout may return before the old service disappears. Do not confuse that old job
        # with a successful bootstrap of its replacement.
        wait_unloaded()
    if args.action in {'start', 'restart'}:
        environment = plistlib.loads(plist.read_bytes()).get('EnvironmentVariables', {}) if plist.exists() else {}
        environment.update(PATH=os.environ['PATH'], CODEX_BIN=shutil.which('codex') or 'codex', PYTHONUNBUFFERED='1')
        conf = {'Label': LABEL, 'WorkingDirectory': str(ROOT),
                'ProgramArguments': [str(ROOT / '.venv/bin/python'), '-m', 'wingman'],
                'RunAtLoad': True, 'KeepAlive': True, 'ThrottleInterval': 10,
                'StandardOutPath': str(runtime / 'service.log'), 'StandardErrorPath': str(runtime / 'service-error.log'),
                'EnvironmentVariables': environment,
                'SoftResourceLimits': {'NumberOfFiles': 32768}}
        plist.write_bytes(plistlib.dumps(conf))
        if not loaded():
            result = subprocess.run(['launchctl', 'bootstrap', DOMAIN, str(plist)], capture_output=True, text=True)
            if result.returncode:
                sys.exit(result.stderr)
        wait_ready()
        print('Wingman Newman service ready. Tracker: http://127.0.0.1:4520')
    if args.action == 'status':
        try:
            with urllib.request.urlopen('http://127.0.0.1:4520/health', timeout=5) as reply:
                print(json.dumps(json.load(reply), indent=2))
        except Exception as exc:
            print('Service is not responding:', type(exc).__name__)
            sys.exit(1)
    if args.action == 'stop':
        print('Wingman Newman service stopped; product processes and durable state retained.')


if __name__ == '__main__':
    main()
