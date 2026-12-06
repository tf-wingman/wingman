"""Multiplexed newline JSON-RPC for provider-owned stdio processes."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal

NotificationHandler = Callable[[str, dict], None]
RequestHandler = Callable[[str, dict], Awaitable[Any]]


class ProcessClosed(RuntimeError):
    """The transport ended; this alone says nothing about saved thread loss."""


class RemoteError(RuntimeError):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


class RequestTimeout(TimeoutError):
    """The provider may have consumed the request; automatic retry is unsafe."""


class JsonRpcProcess:
    def __init__(self, process, on_notification=None, on_request=None, *, protocol="jsonrpc2"):
        self.process = process
        self.protocol = protocol
        self.on_notification: NotificationHandler | None = on_notification
        self.on_request: RequestHandler | None = on_request
        self.pending: dict[int, asyncio.Future] = {}
        self._sequence = 0
        self._write_lock = asyncio.Lock()
        self._callbacks: set[asyncio.Task] = set()
        self._closed = False
        self._reader = asyncio.create_task(self._read())

    @property
    def closed(self):
        return self._closed or self.process.returncode is not None

    @classmethod
    async def start(
        cls,
        command: Sequence[str],
        *,
        cwd: Path,
        on_notification: NotificationHandler | None = None,
        on_request: RequestHandler | None = None,
        env: dict[str, str] | None = None,
        protocol: Literal["jsonrpc2", "codex"] = "jsonrpc2",
    ):
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            # stdout is the protocol; provider-private diagnostics stay out of
            # Conversation and cannot fill an undrained stderr pipe.
            stderr=asyncio.subprocess.DEVNULL,
            limit=8 * 1024 * 1024,
        )
        return cls(process, on_notification, on_request, protocol=protocol)

    async def _send(self, frame: dict):
        if self.protocol == "codex":
            frame = {key: value for key, value in frame.items() if key != "jsonrpc"}
        encoded = (json.dumps(frame, allow_nan=False, separators=(",", ":")) + "\n").encode()
        async with self._write_lock:
            if self._closed:
                raise ProcessClosed("The provider connection is closed")
            try:
                self.process.stdin.write(encoded)
                await self.process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as error:
                raise ProcessClosed("The provider input closed") from error

    async def call(self, method: str, params: dict, *, timeout: float | None = 30):
        self._sequence += 1
        request_id = self._sequence
        result = asyncio.get_running_loop().create_future()
        self.pending[request_id] = result
        try:
            try:
                async with asyncio.timeout(timeout):
                    await self._send(
                        {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
                    )
                    return await result
            except TimeoutError as error:
                raise RequestTimeout(f"Provider request timed out: {method}") from error
        finally:
            self.pending.pop(request_id, None)
            if not result.done():
                result.cancel()

    async def notify(self, method: str, params: dict):
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _answer(self, frame):
        try:
            if self.on_request is None:
                raise RemoteError(-32601, "Client method is unavailable")
            result = await self.on_request(frame["method"], frame.get("params", {}))
            response = {"result": result}
        except RemoteError as error:
            response = {"error": {"code": error.code, "message": str(error), "data": error.data}}
        except asyncio.CancelledError:
            raise
        except Exception:
            response = {"error": {"code": -32603, "message": "Client request failed"}}
        try:
            await self._send({"jsonrpc": "2.0", "id": frame["id"], **response})
        except ProcessClosed:
            pass

    async def _read(self):
        failure = ProcessClosed("The provider protocol stream ended")
        try:
            while raw := await self.process.stdout.readline():
                frame = json.loads(raw)
                if not isinstance(frame, dict) or (
                    frame.get("jsonrpc") != "2.0"
                    and not (self.protocol == "codex" and "jsonrpc" not in frame)
                ):
                    raise ValueError("Invalid provider JSON-RPC frame")
                if "method" in frame:
                    if "id" in frame:
                        task = asyncio.create_task(self._answer(frame))
                        self._callbacks.add(task)
                        task.add_done_callback(self._callbacks.discard)
                    elif self.on_notification:
                        # Synchronous callbacks preserve wire ordering. They
                        # collect state or enqueue events; they never block on IO.
                        self.on_notification(frame["method"], frame.get("params", {}))
                elif (
                    result := self.pending.get(frame.get("id"))
                ) is not None and not result.done():
                    if "error" in frame:
                        error = frame["error"]
                        result.set_exception(
                            RemoteError(error["code"], error["message"], error.get("data"))
                        )
                    elif "result" in frame:
                        result.set_result(frame["result"])
                    else:
                        raise ValueError("Provider response has no result or error")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            failure = ProcessClosed(f"Provider protocol failed: {type(error).__name__}")
        finally:
            self._closed = True
            for result in tuple(self.pending.values()):
                if not result.done():
                    result.set_exception(failure)

    async def close(self):
        self.process.stdin.close()
        try:
            await asyncio.wait_for(self.process.wait(), 3)
        except TimeoutError:
            self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), 2)
            except TimeoutError:
                self.process.kill()
                await self.process.wait()
        self._reader.cancel()
        for task in tuple(self._callbacks):
            task.cancel()
        await asyncio.gather(self._reader, *self._callbacks, return_exceptions=True)

    async def wait_closed(self):
        await asyncio.shield(self._reader)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.close()
