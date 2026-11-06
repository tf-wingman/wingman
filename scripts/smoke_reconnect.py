"""Drop an isolated SSH transport and prove automatic recovery; no product agents run."""
import asyncio
import argparse
from dataclasses import replace
import json
from pathlib import Path
import time

from wingman.config import Config
from wingman.hosts import Host
from wingman.runtime import Runtime
from wingman.store import Store


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', help='SSH host ID; defaults to the configured project host')
    options = parser.parse_args()
    config = Config.load()
    host_id = options.host or config.default_project_host
    host = config.hosts.get(host_id)
    if not host or not host.ssh_target:
        parser.error('Select a configured SSH host with --host')
    root = Path('/tmp/wingman/ssh-reconnect-smoke')
    remote = replace(host, root=host.root + '/.wingman-smoke/reconnect')
    s = Store(root)
    r = Runtime(Config(root=root, hosts={'mac': Host('mac', str(root), 1), host_id: remote},
                       host_retry_seconds=1, host_retry_max_seconds=2), s)
    watcher = None
    try:
        await r.start_host(host_id)
        assert r.host_online[host_id], r.host_errors
        old = r.clients[host_id]
        old_pid = old.proc.pid
        watcher = asyncio.create_task(r.reconnect_hosts())
        started = time.monotonic()
        old.proc.terminate()  # Only this temporary test's owned SSH connection.
        async with asyncio.timeout(40):
            while r.clients[host_id] is old or not r.host_online[host_id]:
                await asyncio.sleep(.05)
        probe = await r.clients[host_id].rpc('command/exec',
            {'command': ['uname', '-n'], 'cwd': remote.root, 'timeoutMs': 5000})
        assert probe['exitCode'] == 0 and probe['stdout'].strip(), probe
        print(json.dumps({'host': host_id, 'reconnected': True,
                          'elapsed_seconds': round(time.monotonic() - started, 2),
                          'old_ssh_pid': old_pid, 'new_ssh_pid': r.clients[host_id].proc.pid,
                          'remote_hostname': probe['stdout'].strip(),
                          'endpoint_changed': r.connected_host[host_id].ssh_target != host.ssh_target,
                          'retry_events': len(s.rows("select id from events where kind='host.retry'"))}))
    finally:
        if watcher:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
        await r.close()
        s.db.close()


asyncio.run(main())
