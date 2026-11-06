"""Live transport test before production activation. No Wingman project is created."""
import asyncio
from pathlib import Path
import time
import argparse
from dataclasses import replace
from types import SimpleNamespace
from wingman.codex import Codex
from wingman.config import Config


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='mac', help='Host ID from the local configuration')
    options = parser.parse_args()
    config = Config.load()
    root = Path('/tmp/wingman/codex-smoke')
    root.mkdir(parents=True, exist_ok=True)
    received, terminal = [], []

    async def event(msg):
        if msg.get('method') == 'turn/completed':
            terminal.append(msg['params']['turn'])

    async def request(msg):
        p = msg.get('params', {})
        if msg['method'] != 'item/tool/call' or p['tool'] != 'wingman_smoke':
            raise RuntimeError('Unexpected smoke request: ' + msg['method'])
        received.append(p)
        return {'success': True, 'contentItems': [{'type': 'inputText', 'text': 'WINGMAN_PROTOCOL_OK'}]}

    host = None
    if options.host != 'mac':
        host = config.hosts.get(options.host)
        if not host or not host.ssh_target:
            parser.error('--host must name a configured SSH host or mac')
        host = replace(host, root=host.root + '/.wingman-smoke/codex')
        fixture = SimpleNamespace(root=root, rows=lambda *_: [
            {'path': 'DIRECTIVES/HARNESS/SMOKE.md', 'content': 'WINGMAN_SSH_MIRROR_OK'}])
        await host.sync(fixture, 'protocol-smoke')
    c = Codex(Config(root=root, codex_bin=config.codex_bin), event, request, host=host)
    try:
        await c.start()
        if host:
            probe = await c.rpc('command/exec', {'command': ['sh', '-c',
                'uname -s; getconf _NPROCESSORS_ONLN; pwd; cat protocol-smoke/DIRECTIVES/HARNESS/SMOKE.md'],
                'cwd': host.root, 'timeoutMs': 10000})
            assert probe['exitCode'] == 0 and 'Linux' in probe['stdout'] and 'WINGMAN_SSH_MIRROR_OK' in probe['stdout'], probe
            print({'host': options.host, 'remote_execution': probe['stdout'].splitlines()})
        models = (await c.rpc('model/list', {}))['data']
        model = next(m['model'] for m in models if m.get('isDefault'))
        thread = (await c.rpc('thread/start', {'cwd': host.root if host else str(root), 'model': model, 'ephemeral': True,
            'approvalPolicy': 'never', 'sandbox': 'read-only',
            'dynamicTools': [{'type': 'function', 'name': 'wingman_smoke', 'description': 'Return transport marker.',
                             'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False}}],
            'developerInstructions': 'Transport test. Call wingman_smoke once, then return its marker. Do not use other tools.'}))['thread']['id']
        await c.rpc('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'Run the transport marker check.'}]})
        deadline = time.monotonic() + 180
        while not terminal and time.monotonic() < deadline:
            await asyncio.sleep(.2)
        assert terminal and terminal[0]['status'] == 'completed', terminal
        assert len(received) == 1, received
        print({'model': model, 'dynamic_tool_calls': len(received), 'status': terminal[0]['status']})
    finally:
        await c.close()


asyncio.run(main())
