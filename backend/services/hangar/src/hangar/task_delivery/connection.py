"""Hangar initiates Formation WSS, receives work and reports only durable native evidence."""

import asyncio
import ssl
from time import monotonic
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException
from wingman_wire import API_MAJOR
from wingman_wire.client import ServiceClient, ServiceMismatch
from wingman_wire.errors import ApiError
from wingman_wire.protocol import (
    FRAME_ADAPTER,
    Delivery,
    Dispatch,
    Notice,
    ProjectRequest,
    Register,
    Registered,
    Stop,
)
from wingman_wire.transport import websocket_url

from hangar.task_delivery.admission import accept_start
from hangar.task_delivery.notice import accept_notice
from hangar.task_delivery.outbox import TaskOutbox
from hangar.task_delivery.project_request import accept as accept_project_request
from hangar.task_delivery.state import STATE, refresh
from hangar.task_delivery.stopping import StopController
from hangar.task_delivery.updates import UpdateController


class FormationConnection:
    def __init__(self, database, settings, harness, registry_changed):
        self.database = database
        self.settings = settings
        self.harness = harness
        self.registry_changed = registry_changed
        self.outbox = TaskOutbox(database, settings)
        self.stops = StopController(database, settings, harness)
        self.updates = UpdateController(database, settings, harness)
        self.wake = asyncio.Event()
        self.registered = asyncio.Event()
        self.socket = None
        self.send_lock = asyncio.Lock()
        self.sent = {}
        self.stop_sent = {}
        self.generation = None
        self.registrations = set()
        self.last_error = None

    async def send(self, frame):
        async with self.send_lock:
            await asyncio.wait_for(self.socket.send(frame.model_dump_json()), 5)

    async def registration(self):
        async with self.database.transaction() as connection:
            rows = await (
                await connection.execute(
                    "SELECT a.id,g.code AS base_group,s.code AS status,b.provider_thread_ref "
                    "FROM hangar.agent_instance a JOIN hangar.base_group g ON g.id=a.base_group_id "
                    "JOIN hangar.instance_status s ON s.id=a.status_id "
                    "LEFT JOIN hangar.thread_binding b ON b.instance_id=a.id "
                    "WHERE a.node_id=%s AND a.ended_at IS NULL AND g.code<>'direct' ORDER BY a.id",
                    (self.settings.node_id,),
                )
            ).fetchall()
        instances = [
            {
                "agent_id": row["id"],
                "base_group": row["base_group"],
                "status": row["status"],
                "thread_state": "available"
                if row["provider_thread_ref"] and row["status"] not in ("uncertain", "provisioning")
                else "unknown",
            }
            for row in rows
        ]
        registration_id = uuid4()
        self.registrations.add(registration_id)
        parts = [
            instances[offset : offset + 1000] for offset in range(0, len(instances), 1000)
        ] or [[]]
        for index, items in enumerate(parts):
            await self.send(
                Register(
                    type="register",
                    node_id=self.settings.node_id,
                    cluster_id=self.settings.cluster_id,
                    protocol_major=API_MAJOR,
                    registration_id=registration_id,
                    part=index,
                    final=index == len(parts) - 1,
                    instances=items,
                )
            )

    async def report(self, frame, *, force=False):
        encoded = frame.model_dump_json()
        if force or self.sent.get(frame.dispatch_id) != encoded:
            await self.send(frame)
            self.sent[frame.dispatch_id] = encoded

    async def dispatch(self, frame):
        try:
            stored = (
                await self.updates.accept(frame)
                if frame.operation == "update"
                else (await accept_start(self.database, self.settings, frame))
            )
        except ApiError as error:
            self.last_error = error.body.code
            if error.status != 503:
                await self.socket.close(code=1008, reason=error.body.code)
            return
        reports = (
            await self.updates.reports()
            if frame.operation == "update"
            else (await refresh(self.database, self.settings.node_id))
        )
        current = next(
            (report for report in reports if report.dispatch_id == frame.dispatch_id), None
        )
        if current is None:
            current = Delivery(
                type="delivery",
                dispatch_id=frame.dispatch_id,
                agent_id=frame.agent_id,
                state=STATE[stored["state_id"]],
                observed_at=stored["confirmed_at"] or stored["updated_at"],
                conversation_entry_id=stored["input_entry_id"],
                provider_turn_ref=stored["provider_turn_ref"],
                reason=stored["reason"],
            )
        await self.report(current, force=True)
        if current.state in ("accepted", "started"):
            if frame.operation == "update":
                self.updates.start(frame.dispatch_id)
            else:
                self.harness.start(frame.dispatch_id)
        self.wake.set()

    async def notice(self, frame):
        try:
            stored = await accept_notice(
                self.database, self.settings, frame, files=self.harness.files
            )
        except ApiError as error:
            self.last_error = error.body.code
            if error.status != 503:
                await self.socket.close(code=1008, reason=error.body.code)
            return
        reports = await refresh(self.database, self.settings.node_id)
        current = next(
            (report for report in reports if report.dispatch_id == frame.dispatch_id), None
        )
        if current is None:
            current = Delivery(
                type="delivery",
                dispatch_id=frame.dispatch_id,
                agent_id=frame.agent_id,
                state=STATE[stored["state_id"]],
                observed_at=stored["confirmed_at"] or stored["updated_at"],
                conversation_entry_id=stored["input_entry_id"],
                provider_turn_ref=stored["provider_turn_ref"],
                reason=stored["reason"],
            )
        await self.report(current, force=True)
        if current.state == "accepted":
            self.harness.start(frame.dispatch_id)
        self.wake.set()

    async def report_stop(self, frame, *, force=False):
        encoded = frame.model_dump_json()
        if force or self.stop_sent.get(frame.stop_id) != encoded:
            await self.send(frame)
            self.stop_sent[frame.stop_id] = encoded

    async def receive(self):
        async for raw in self.socket:
            frame = FRAME_ADAPTER.validate_json(raw)
            if isinstance(frame, Registered):
                if frame.registration_id not in self.registrations:
                    raise ServiceMismatch("Formation acknowledged an unknown registration")
                if self.generation is not None and frame.generation != self.generation:
                    raise ServiceMismatch("Formation changed the live connection generation")
                self.generation = frame.generation
                self.registrations.discard(frame.registration_id)
                self.registered.set()
                self.wake.set()
            elif isinstance(frame, Notice):
                if not self.registered.is_set():
                    raise ServiceMismatch("Formation notified before accepting registration")
                await self.notice(frame)
            elif isinstance(frame, ProjectRequest):
                if not self.registered.is_set():
                    raise ServiceMismatch("Formation dispatched before accepting registration")
                try:
                    await accept_project_request(
                        self.database, self.settings, frame, files=self.harness.files
                    )
                except ApiError as error:
                    self.last_error = error.body.code
                    if not error.body.retryable:
                        await self.socket.close(code=1008, reason=error.body.code)
                else:
                    self.harness.start(frame.request_id)
            elif isinstance(frame, Dispatch):
                if not self.registered.is_set():
                    raise ServiceMismatch("Formation dispatched before accepting registration")
                await self.dispatch(frame)
            elif isinstance(frame, Stop):
                if not self.registered.is_set():
                    raise ServiceMismatch("Formation stopped work before accepting registration")
                try:
                    report = await self.stops.accept(frame)
                except ApiError as error:
                    await self.socket.close(code=1008, reason=error.body.code)
                    return
                await self.report_stop(report, force=True)
                self.stops.start(frame.stop_id)
                self.wake.set()
            else:
                raise ServiceMismatch("Formation sent an unsupported frame")

    async def monitor(self):
        await self.registered.wait()
        registration_at = monotonic()
        while True:
            self.wake.clear()
            self.harness.changed.clear()
            self.stops.changed.clear()
            self.updates.changed.clear()
            if (
                self.registry_changed.is_set()
                or monotonic() - registration_at >= self.settings.heartbeat_interval
            ):
                self.registry_changed.clear()
                await self.registration()
                registration_at = monotonic()
            stopped = await self.stops.reports()
            current_stops = {frame.stop_id for frame in stopped}
            self.stop_sent = {
                key: value for key, value in self.stop_sent.items() if key in current_stops
            }
            for frame in stopped:
                await self.report_stop(frame)
            reports = [
                *await self.updates.reports(),
                *await refresh(self.database, self.settings.node_id),
            ]
            live = {frame.dispatch_id for frame in reports}
            self.sent = {key: value for key, value in self.sent.items() if key in live}
            for frame in reports:
                await self.report(frame)
            for dispatch_id in await self.outbox.drain():
                self.sent.pop(dispatch_id, None)
                self.wake.set()
            waits = [
                asyncio.create_task(event.wait())
                for event in [
                    self.wake,
                    self.harness.changed,
                    self.registry_changed,
                    self.stops.changed,
                    self.updates.changed,
                ]
            ]
            try:
                await asyncio.wait(waits, timeout=1, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in waits:
                    task.cancel()
                await asyncio.gather(*waits, return_exceptions=True)

    async def session(self, socket):
        self.socket = socket
        self.registered.clear()
        self.generation = None
        self.registrations.clear()
        self.sent.clear()
        self.stop_sent.clear()
        await self.registration()
        tasks = [asyncio.create_task(self.receive()), asyncio.create_task(self.monitor())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.socket = None

    async def run(self):
        if not self.settings.formation_url:
            await asyncio.Event().wait()
        delay = 0.2
        while True:
            try:
                async with ServiceClient(
                    self.settings.formation_url,
                    "formation",
                    ca_file=self.settings.tls.ca_file,
                    allow_insecure_http=self.settings.allow_insecure_http,
                ) as service:
                    url = websocket_url(
                        str(
                            service.http.base_url.join(
                                f"runtime/nodes/{self.settings.node_id}/connection"
                            )
                        )
                    )
                    context = (
                        ssl.create_default_context(cafile=self.settings.tls.ca_file)
                        if url.startswith("wss://")
                        else None
                    )
                    async with connect(
                        url, ssl=context, max_size=8 * 1024 * 1024, close_timeout=3
                    ) as socket:
                        await self.session(socket)
                self.last_error = None
            except OSError, httpx.HTTPError, WebSocketException, ServiceMismatch, ValueError:
                self.last_error = "formation_disconnected"
            if self.registered.is_set():
                delay = 0.2
            await asyncio.sleep(delay)
            delay = min(delay * 2, 5)

    async def close(self):
        await self.stops.close()
        await self.updates.close()
