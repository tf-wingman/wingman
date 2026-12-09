"""One persistent node-initiated WebSocket carries registration and durable dispatch reports."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import UUID

import anyio
from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from wingman_wire.errors import ApiError
from wingman_wire.http import representation
from wingman_wire.protocol import FRAME_ADAPTER, Delivery, Register, Stopped

from formation.project.request import ready as manager_requests
from formation.scheduling_dispatch import backlog, notices, registry, retirement, stops, updates
from formation.task.execution import delivery
from formation.task.replacement import release_ready
from formation.task.stopping import expire


@dataclass
class Peer:
    node_id: UUID
    generation: UUID
    socket: WebSocket
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, body):
        async with self.lock:
            await asyncio.wait_for(self.socket.send_json(body), 5)


class DispatchHub:
    def __init__(self, database, settings):
        self.database = database
        self.settings = settings
        self.peers = {}
        self.wake = asyncio.Event()

    async def connection(self, socket, node_id):
        try:
            generation, _ = await registry.connect(self.database, node_id)
        except ApiError as error:
            await socket.close(code=1008, reason=error.body.code)
            return
        peer = Peer(node_id, generation, socket)
        try:
            await socket.accept()
            previous = self.peers.get(node_id)
            self.peers[node_id] = peer
            if previous:
                try:
                    await previous.socket.close(code=1000, reason="Connection replaced")
                except OSError, RuntimeError:
                    pass
            while True:
                frame = FRAME_ADAPTER.validate_json(await socket.receive_text())
                if isinstance(frame, Register):
                    accepted = await registry.register(self.database, node_id, generation, frame)
                    if accepted:
                        await peer.send(accepted.model_dump(mode="json"))
                        self.wake.set()
                elif isinstance(frame, Delivery):
                    await delivery(self.database, node_id, frame, generation)
                    self.wake.set()
                elif isinstance(frame, Stopped):
                    await stops.stopped(self.database, node_id, frame, generation)
                    self.wake.set()
                else:
                    raise ApiError(422, "unexpected_frame", "Node sent an unexpected frame")
        except WebSocketDisconnect:
            pass
        except ApiError, ValidationError, ValueError:
            await socket.close(code=1008, reason="Invalid runtime frame or replaced connection")
        finally:
            if self.peers.get(node_id) is peer:
                self.peers.pop(node_id, None)
            with anyio.CancelScope(shield=True):
                await registry.disconnect(self.database, node_id, generation)

    async def _send(self, node_id, generation, body):
        peer = self.peers.get(node_id)
        if not peer or peer.generation != generation:
            return
        try:
            await peer.send(body)
        except OSError, RuntimeError, TimeoutError:
            await registry.disconnect(self.database, node_id, generation)
            try:
                await peer.socket.close(code=1011, reason="Runtime send failed")
            except OSError, RuntimeError:
                pass

    async def run(self):
        while True:
            self.wake.clear()
            await expire(self.database)
            await release_ready(self.database)
            peers = {node_id: peer.generation for node_id, peer in self.peers.items()}
            control = await stops.ready(self.database, peers)
            await asyncio.gather(*(self._send(*item) for item in control))
            steering = await updates.ready(self.database, peers)
            await asyncio.gather(*(self._send(*item) for item in steering))
            followed = await notices.ready(self.database, peers)
            await asyncio.gather(*(self._send(*item) for item in followed))
            projects = await manager_requests(self.database, peers)
            await asyncio.gather(*(self._send(*item) for item in projects))
            outgoing = await backlog.ready(
                self.database,
                peers,
                self.settings.dispatch_concurrency,
            )
            await asyncio.gather(*(self._send(*item) for item in outgoing))
            try:
                await asyncio.wait_for(self.wake.wait(), 1)
            except TimeoutError:
                pass

    async def close(self):
        for peer in list(self.peers.values()):
            try:
                await peer.socket.close(code=1001, reason="Formation is stopping")
            except OSError, RuntimeError:
                pass


@asynccontextmanager
async def lifespan(app):
    hub = DispatchHub(app.state.database, app.state.settings)
    app.state.dispatcher = hub
    worker = asyncio.create_task(hub.run())
    app.state.supervisors.append(worker)
    try:
        yield
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await hub.close()


def configure(app):
    router = APIRouter(prefix=app.state.settings.api_prefix)
    app.state.capabilities.append("task_dispatch")

    @router.websocket("/runtime/nodes/{node_id}/connection")
    async def runtime_connection(socket: WebSocket, node_id: UUID):
        await app.state.dispatcher.connection(socket, node_id)

    @router.put(
        "/runtime/nodes/{node_id}/retirement-fences/{operation_id}",
        response_model=retirement.FenceResult,
    )
    async def prepare_retirement(
        node_id: UUID,
        operation_id: UUID,
        body: retirement.FenceRequest,
        request: Request,
    ):
        result = await retirement.fence(app.state.database, node_id, operation_id, body)
        return representation(request, retirement.FenceResult.model_validate(result))

    @router.delete(
        "/runtime/nodes/{node_id}/retirement-fences/{operation_id}",
        response_model=retirement.FenceResult,
    )
    async def release_retirement(node_id: UUID, operation_id: UUID, request: Request):
        result = await retirement.finish(app.state.database, node_id, operation_id, committed=False)
        app.state.dispatcher.wake.set()
        return representation(request, retirement.FenceResult.model_validate(result))

    @router.post(
        "/runtime/nodes/{node_id}/retirement-fences/{operation_id}/commit",
        response_model=retirement.FenceResult,
    )
    async def commit_retirement(node_id: UUID, operation_id: UUID, request: Request):
        result = await retirement.finish(app.state.database, node_id, operation_id, committed=True)
        return representation(request, retirement.FenceResult.model_validate(result))

    app.include_router(router)
