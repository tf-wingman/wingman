"""Owned JSON-RPC subprocess transport, independent of a coding engine."""
import asyncio
import contextlib
import json
import os
import signal
import uuid


class JsonRpcProcess:
    def __init__(self, config, on_event, on_request):
        self.config, self.on_event, self.on_request = config, on_event, on_request
        self.proc = None
        self.pending = {}
        self.write_lock = asyncio.Lock()
        self.tasks = set()
        self.reader_task = None
        self.stderr_task = None

    async def write(self, msg):
        async with self.write_lock:
            if not self.proc or self.proc.returncode is not None:
                raise RuntimeError('Agent runtime is offline')
            self.proc.stdin.write((json.dumps(msg) + '\n').encode())
            await self.proc.stdin.drain()

    async def rpc(self, method, params, timeout=90):
        rid = 'wm-' + uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[rid] = future
        try:
            await self.write({'id': rid, 'method': method, 'params': params})
            reply = await asyncio.wait_for(future, timeout)
            if 'error' in reply:
                raise RuntimeError(f'{method}: {reply["error"]}')
            return reply.get('result', {})
        except asyncio.TimeoutError:
            raise RuntimeError(f'{method}: provider acknowledgment timed out; outcome unknown') from None
        finally:
            self.pending.pop(rid, None)

    async def respond(self, message):
        try:
            result = await self.on_request(message)
            await self.write({'id': message['id'], 'result': result})
        except Exception as exc:
            with contextlib.suppress(Exception):
                await self.write({'id': message['id'], 'error': {'code': -32603, 'message': str(exc)}})

    async def read(self):
        try:
            while line := await self.proc.stdout.readline():
                try:
                    msg = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if 'id' in msg and 'method' in msg:
                    task = asyncio.create_task(self.respond(msg))
                    self.tasks.add(task)
                    task.add_done_callback(self.tasks.discard)
                elif 'id' in msg:
                    future = self.pending.get(msg['id'])
                    if future and not future.done():
                        future.set_result(msg)
                else:
                    await self.on_event(msg)
        finally:
            for future in list(self.pending.values()):
                if not future.done():
                    future.set_exception(RuntimeError('Agent connection closed; outcome unknown'))
            await self.on_event({'method': 'wingman/runtimeExited', 'params': {}})

    async def drain_stderr(self):
        # Bound diagnostics rather than storing prompt/command contents from third-party tools.
        while await self.proc.stderr.readline():
            pass

    def signal_transport(self, sig):
        with contextlib.suppress(ProcessLookupError):
            try:
                os.killpg(self.proc.pid, sig)
            except PermissionError:
                self.proc.send_signal(sig)

    async def close(self):
        # Stop dispatch before taking the request-task snapshot. Otherwise a buffered
        # callback could be spawned after cleanup and outlive the replaced connection.
        if self.reader_task:
            self.reader_task.cancel()
            await asyncio.gather(self.reader_task, return_exceptions=True)
        requests = list(self.tasks)
        for task in requests:
            task.cancel()
        if self.proc and self.proc.returncode is None:
            self.signal_transport(signal.SIGTERM)
            try:
                await asyncio.wait_for(self.proc.wait(), 8)
            except asyncio.TimeoutError:
                self.signal_transport(signal.SIGKILL)
                await asyncio.wait_for(self.proc.wait(), 8)
        for task in [self.reader_task, self.stderr_task]:
            if task:
                task.cancel()
        await asyncio.gather(*requests, *[t for t in [self.reader_task, self.stderr_task] if t],
                             return_exceptions=True)
