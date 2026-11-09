"""Owned OpenCode transport; shares Wingman's job and tool dispatcher, not Codex sessions."""
import asyncio
import os
from pathlib import Path
import sys
from .codex import Codex


class OpenCode(Codex):
    async def start(self):
        env = dict(os.environ)
        env.pop('TELEGRAM_BOT_TOKEN', None)
        if self.host and self.host.ssh_target:
            command = self.host.command('opencode')
            cwd = self.config.root
        else:
            command = [sys.executable, str(Path(__file__).with_name('opencode_worker.py')),
                       '--root', str(self.host.root if self.host else self.config.root), '--opencode', self.config.opencode_bin]
            cwd = self.config.root
        self.proc = await asyncio.create_subprocess_exec(*command, cwd=cwd, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=32 * 1024 * 1024, start_new_session=True)
        self.reader_task = asyncio.create_task(self.read())
        self.stderr_task = asyncio.create_task(self.drain_stderr())
        await self.rpc('initialize', {})
