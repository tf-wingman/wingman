"""Opt-in Claude Code SDK transport. SDK imports stay on the selected execution host."""
import asyncio
import os
from pathlib import Path
from .codex import Codex


class Claude(Codex):
    async def start(self):
        if not self.host or self.host.claude_enabled is not True:
            raise RuntimeError('Claude Code is disabled on the assigned host; operator activation required')
        # Never lend coordinator provider, audio, or Telegram credentials to this engine.
        allowed = {'HOME', 'PATH', 'SHELL', 'USER', 'LOGNAME', 'LANG', 'TERM', 'TMPDIR',
                   'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME'}
        env = {k: v for k, v in os.environ.items() if k in allowed or k.startswith('LC_')}
        if self.host.ssh_target:
            command = self.host.command('claude')
        else:
            command = [self.host.python, str(Path(__file__).with_name('claude_worker.py')),
                       '--root', self.host.root, '--claude', self.host.claude_bin]
        self.proc = await asyncio.create_subprocess_exec(*command, cwd=self.config.root, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=32 * 1024 * 1024, start_new_session=True)
        self.reader_task = asyncio.create_task(self.read())
        self.stderr_task = asyncio.create_task(self.drain_stderr())
        await self.rpc('initialize', {})
