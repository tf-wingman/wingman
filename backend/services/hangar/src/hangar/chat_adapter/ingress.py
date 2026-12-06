"""A node admits cross-platform headers in callback order, before attachment or model I/O."""

import asyncio

import psycopg
from psycopg_pool import PoolTimeout

from hangar.chat_adapter.inbox import receive
from hangar.chat_adapter.transport import TransportError


class Ingress:
    def __init__(self, database, settings, *, on_commit=None, record=receive, retry_delay=1):
        self.database, self.settings = database, settings
        self.on_commit, self.record, self.retry_delay = on_commit, record, retry_delay
        self.queue = asyncio.Queue()
        self.error_code = None
        self.closed = False

    def accept(self, message):
        receipt = asyncio.get_running_loop().create_future()
        receipt.add_done_callback(self._observe)
        if self.closed:
            receipt.set_exception(TransportError("chat_input_unavailable", retryable=True))
            return receipt
        self.queue.put_nowait((message.model_copy(deep=True), receipt))
        return receipt

    @staticmethod
    def _observe(receipt):
        if not receipt.cancelled():
            receipt.exception()

    async def run(self):
        while True:
            message, receipt = await self.queue.get()
            try:
                while True:
                    try:
                        original = await self.record(self.database, self.settings, message)
                    except psycopg.Error, PoolTimeout:
                        # Retain the head, including after a lost commit reply.
                        self.error_code = "database_unavailable"
                        await asyncio.sleep(self.retry_delay)
                        continue
                    except Exception:
                        if not receipt.done():
                            receipt.set_exception(
                                TransportError("chat_input_unavailable", retryable=True)
                            )
                        break
                    self.error_code = None
                    if not receipt.done():
                        receipt.set_result(original)
                    if self.on_commit:
                        self.on_commit()
                    break
            except asyncio.CancelledError:
                if not receipt.done():
                    receipt.cancel()
                raise
            finally:
                self.queue.task_done()

    def close(self):
        self.closed = True
        while not self.queue.empty():
            _, receipt = self.queue.get_nowait()
            if not receipt.done():
                receipt.cancel()
            self.queue.task_done()
