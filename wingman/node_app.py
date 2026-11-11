"""Standalone node HTTP surface: web chat, membership, settings and execution."""
import asyncio
from contextlib import asynccontextmanager
import fcntl
import os
from pathlib import Path
import tempfile
import time
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, ConfigDict, Field

from .agent_session import AgentSession
from .cluster import Certificate, Cluster, Election
from .journal import Journal
from .node_config import NodeConfig
from .node_runtime import NodeRuntime, Unavailable
from .task_client import TaskServiceError

WEB = Path(__file__).parent / 'web'
ID = r'^[a-zA-Z0-9_-]{1,80}$'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class ChatInput(Model):
    request_id: str = Field(pattern=ID)
    conversation_id: str = Field(pattern=ID)
    text: str = Field(min_length=1, max_length=50000)


class ChatEvent(Model):
    id: str = Field(min_length=1, max_length=200)
    request_id: str = Field(pattern=ID)
    conversation_id: str = Field(pattern=ID)
    text: str = Field(max_length=100000)
    role: Literal['user', 'assistant']
    actor: str = Field(min_length=1, max_length=400)
    at: float = Field(ge=0)
    reply_to: str | None = None
    error: bool = False


class ForwardChat(Model):
    network_id: str
    event: ChatEvent
    history: list[ChatEvent] = Field(default_factory=list, max_length=2000)


class Events(Model):
    network_id: str
    events: list[ChatEvent] = Field(max_length=200)


class EventQuery(Model):
    network_id: str
    ids: list[str] = Field(max_length=200)


class Execution(Model):
    task_id: str = Field(pattern=ID)
    agent_name: Literal['ProductMaster', 'TechMaster', 'Worker']
    mode: Literal['run', 'review'] = 'run'
    leader_id: str
    view: str
    term: int = Field(ge=1)


class Dispatch(Model):
    task_id: str = Field(pattern=ID)
    node_id: str
    agent_name: Literal['ProductMaster', 'TechMaster', 'Worker']
    mode: Literal['run', 'review'] = 'run'
    actor: str | None = None
    forwarded: bool = False


class Settings(Model):
    network_id: str
    advertise_url: str
    peers: list[str]
    task_url: str
    capacity: int


def create_app(config=None, session_factory=AgentSession):
    config = config or NodeConfig.load()

    def network(value):
        if value != config.network_id:
            raise HTTPException(409, 'Different network ID')

    async def gossip(app):
        while True:
            for node in list(app.state.cluster.direct.values()):
                try:
                    remote = await app.state.runtime.http.get(node['url'] + '/cluster/events',
                        params={'network_id': config.network_id}, timeout=config.request_timeout)
                    remote.raise_for_status()
                    remote_ids = set(remote.json()['ids'])
                    own = {event['id']: event for event in app.state.journal.events()}
                    missing_remote = sorted(set(own) - remote_ids)
                    for index in range(0, len(missing_remote), 200):
                        await app.state.runtime.remote(node, '/cluster/events', {
                            'network_id': config.network_id,
                            'events': [own[identifier] for identifier in missing_remote[index:index + 200]]})
                    missing_local = sorted(remote_ids - set(own))
                    for index in range(0, len(missing_local), 200):
                        values = await app.state.runtime.remote(node, '/cluster/events/read', {
                            'network_id': config.network_id, 'ids': missing_local[index:index + 200]})
                        for event in values['events']:
                            app.state.journal.append(ChatEvent(**event).model_dump())
                    app.state.sync_error = None
                except Exception as exc:
                    app.state.sync_error = str(exc)
            await asyncio.sleep(5)

    @asynccontextmanager
    async def lifespan(app):
        config.root.mkdir(parents=True, exist_ok=True)
        lock = (config.root / 'service.lock').open('a')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise RuntimeError('Another node service owns this data directory') from None
        journal = Journal(config.root)
        cluster = Cluster(config, journal)
        runtime = NodeRuntime(config, journal, cluster, session_factory=session_factory)
        app.state.journal, app.state.cluster, app.state.runtime = journal, cluster, runtime
        app.state.sync_error = None
        background = [asyncio.create_task(cluster.run()), asyncio.create_task(runtime.schedule()),
                      asyncio.create_task(gossip(app))]
        try:
            yield
        finally:
            for future in background:
                future.cancel()
            await asyncio.gather(*background, return_exceptions=True)
            await runtime.close()
            await cluster.close()
            journal.close()
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    app = FastAPI(title='Wingman', version='0.2.0', lifespan=lifespan)

    @app.exception_handler(Unavailable)
    async def unavailable(request: Request, exc: Unavailable):
        return JSONResponse(status_code=503, content={'detail': str(exc)})

    @app.exception_handler(TaskServiceError)
    async def task_error(request: Request, exc: TaskServiceError):
        return JSONResponse(status_code=exc.status, content={'detail': str(exc)})

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc: ValueError):
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(httpx.HTTPError)
    async def remote_error(request: Request, exc: httpx.HTTPError):
        return JSONResponse(status_code=503, content={'detail': 'A required network service is unavailable'})

    @app.get('/health')
    async def health():
        runtime = app.state.runtime
        return {'service': 'wingman', **app.state.cluster.status(), 'tasks_online': runtime.tasks_online,
                'runtime_error': runtime.error, 'active_agents': [
                    {'task_id': identifier, 'actor': value['actor'], 'mode': value['mode']}
                    for identifier, value in runtime.active.items()], 'sync_error': app.state.sync_error}

    @app.get('/cluster/hello')
    async def hello():
        return app.state.cluster.announcement()

    @app.post('/cluster/vote')
    async def vote(value: Election):
        return app.state.cluster.vote(value)

    @app.post('/cluster/heartbeat')
    async def heartbeat(value: Certificate):
        return app.state.cluster.commit(value)

    @app.get('/cluster/events')
    async def event_ids(network_id: str):
        network(network_id)
        return {'ids': [event['id'] for event in app.state.journal.events()]}

    @app.post('/cluster/events/read')
    async def read_events(value: EventQuery):
        network(value.network_id)
        return {'events': [event for identifier in value.ids if (event := app.state.journal.event(identifier))]}

    @app.post('/cluster/events')
    async def import_events(value: Events):
        network(value.network_id)
        for event in value.events:
            app.state.journal.append(event.model_dump())
        return {'accepted': len(value.events)}

    @app.post('/cluster/chat')
    async def leader_chat(value: ForwardChat):
        network(value.network_id)
        for event in value.history:
            app.state.journal.append(event.model_dump())
        return await app.state.runtime.answer(value.event.model_dump())

    @app.post('/api/chat')
    async def chat(value: ChatInput):
        event = app.state.journal.event('human-' + value.request_id)
        if event and (event['text'] != value.text or event['conversation_id'] != value.conversation_id):
            raise HTTPException(409, 'Request ID is already used by different input')
        if not value.text.strip():
            raise HTTPException(422, 'Message must contain text')
        event = event or ChatEvent(id='human-' + value.request_id, request_id=value.request_id,
            conversation_id=value.conversation_id, text=value.text, role='user',
            actor=config.identity('Human'), at=time.time()).model_dump()
        return await app.state.runtime.chat(event)

    @app.get('/api/chat/{conversation_id}')
    async def conversation(conversation_id: str):
        return {'events': app.state.journal.events(conversation_id)}

    @app.post('/api/dispatch')
    async def dispatch(value: Dispatch):
        return await app.state.runtime.dispatch(value.task_id, value.node_id, value.agent_name,
            value.actor or config.identity('Human'), mode=value.mode, forwarded=value.forwarded)

    @app.post('/api/execute')
    async def execute(value: Execution):
        return await app.state.runtime.execute(value.model_dump())

    @app.get('/api/settings')
    async def settings():
        return config.model_dump(mode='json', include={'node_id', 'host_name', 'network_id', 'advertise_url', 'peers', 'task_url', 'capacity'})

    @app.put('/api/settings')
    async def update_settings(value: Settings):
        nonlocal config
        if app.state.runtime.active:
            raise HTTPException(409, 'Wait for local active tasks to finish before changing network settings')
        proposed = NodeConfig(**{**config.model_dump(), **value.model_dump()})
        path = NodeConfig.file()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(proposed.model_dump_json(indent=2) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        config = proposed
        cluster, runtime = app.state.cluster, app.state.runtime
        cluster.config = runtime.config = proposed
        runtime.tasks.url = proposed.task_url
        cluster.certificate, cluster.leader_until = None, 0
        cluster.direct, cluster.members = {}, (config.node_id,)
        cluster.reciprocal = not config.peers
        return await settings()

    @app.get('/')
    async def index():
        return FileResponse(WEB / 'index.html')

    app.mount('/static', StaticFiles(directory=WEB), name='static')
    return app
