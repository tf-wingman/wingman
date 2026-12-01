"""Smoke-test an installed wheel with chosen assets and disposable explicit state."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

MODULE = 'wingman'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    assets = args.assets.resolve()
    assert (assets/'index.html').is_file()
    origin = Path(importlib.util.find_spec(MODULE).origin).resolve()
    assert origin.is_relative_to(Path(sys.prefix).resolve()), f'Not installed in this environment: {origin}'
    args.scratch.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    environment = dict(os.environ)
    for key in ['PYTHONPATH', 'WINGMAN_CONFIG', 'WINGMAN_TASKS_SERVER_CONFIG']:
        environment.pop(key, None)
    with tempfile.TemporaryDirectory(dir=args.scratch) as directory:
        root = Path(directory)
        help_result = subprocess.run([sys.executable, '-m', MODULE, '--help'], cwd=root,
                                     env=environment, capture_output=True, text=True)
        assert help_result.returncode == 0, help_result.stderr
        missing = subprocess.run([sys.executable, '-m', MODULE], cwd=root,
                                 env=environment, capture_output=True, text=True)
        assert missing.returncode != 0 and 'Configuration required' in missing.stderr
        assert list(root.iterdir()) == [], 'Unconfigured runtime created files'
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        config = dict(bind='127.0.0.1', port=port, frontend=str(assets), database='db/state.sqlite',
                      files='files', tmp='tmp', logs='logs')
        if MODULE == 'wingman':
            (root/'network.json').write_text(json.dumps(dict(network_id='package-smoke', task_url='http://127.0.0.1:1',
                nodes=[dict(node_id='node-a', host_name='node-a', url=url)])))
            config.update(node_id='node-a', network_file='network.json', lock_file='files/service.lock',
                          workspace='projects', coordinator_workspace='files/coordinator', runtime_dir='runtimes',
                          memory_database='db/memory.sqlite', agents=False)
        file = root/'server.json'
        file.write_text(json.dumps(config))
        for run in range(2):
            with (root/'server.log').open('ab') as log:
                process = subprocess.Popen([sys.executable, '-m', MODULE, '--config', str(file)],
                                           cwd=root, env=environment, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic()+15
                    while True:
                        if process.poll() is not None:
                            raise AssertionError((root/'server.log').read_text())
                        try:
                            with opener.open(url+'/health', timeout=1) as response:
                                health = json.load(response)
                            break
                        except (OSError, urllib.error.URLError):
                            if time.monotonic() >= deadline:
                                raise AssertionError((root/'server.log').read_text())
                            time.sleep(.1)
                    assert health['service'] == MODULE.replace('_','-')
                    with opener.open(url) as response:
                        html = response.read()
                    assert html == (assets/'index.html').read_bytes()
                    mount = '/static/' if MODULE=='wingman' else '/assets/'
                    for path in re.findall(r'(?:src|href)=["\']([^"\']+)["\']', html.decode()):
                        if path.startswith(mount):
                            with opener.open(url+path) as response:
                                assert response.read() == (assets/path.removeprefix(mount)).read_bytes()
                    if MODULE=='wingman_tasks':
                        assert health['api_version'] == health['schema_version'] == 1
                        if run == 0:
                            request = urllib.request.Request(url+'/api/workspace/projects',
                                data=json.dumps(dict(id='smoke',name='Smoke',objective='Restart durability')).encode(),
                                headers={'Content-Type':'application/json'},method='POST')
                            with opener.open(request) as response:
                                assert json.load(response)['version'] == 1
                        else:
                            with opener.open(url+'/api/projects/smoke') as response:
                                assert json.load(response)['version'] == 1
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    print(json.dumps(dict(package=MODULE, installed=str(origin), checks=['required-config','external-cwd','configured-assets','restart'])))


if __name__ == '__main__':
    main()
