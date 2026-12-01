"""Standalone node HTTP surface: web chat, membership, settings and execution."""
import asyncio
from contextlib import asynccontextmanager
import fcntl
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import httpx

from wingman.application.session import AgentSession
from wingman.cluster import Certificate, Cluster, Election
from wingman.persistence.journal import Journal, chat_id
from wingman.config import NodeConfig
from wingman.application.runtime import NodeRuntime, Unavailable
from wingman.application.direct import DirectRuntime
from wingman.interfaces import SurfaceHub
from wingman.clients.tasks import TaskServiceError

from .models import ChatInput, ChatEvent, ForwardChat, Events, EventQuery, Execution, Dispatch, Settings, WorkerInput, SelectionInput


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
        for directory in [config.database.parent, config.lock_file.parent, config.files, config.tmp, config.logs, config.runtime_dir]:
            directory.mkdir(parents=True, exist_ok=True)
        lock = config.lock_file.open('a')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise RuntimeError('Another node service owns this data directory') from None
        journal = Journal(config.database)
        cluster = Cluster(config, journal)
        runtime = NodeRuntime(config, journal, cluster, session_factory=session_factory)
        app.state.direct = DirectRuntime(config, journal, session_factory=session_factory)
        app.state.surfaces = SurfaceHub(config, journal, runtime, app.state.direct)
        app.state.surfaces.start()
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
            await app.state.surfaces.close()
            await runtime.close()
            await app.state.direct.close()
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
                'lead_available': config.agents, 'default_agent': config.components.agents.coordinator,
                'interfaces': app.state.surfaces.status(),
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

    @app.get('/api/agents')
    async def agents():
        library = config.components
        return {'agents': [dict(id=name, role=library.agents.templates[value.template].role,
                    scope=value.scope, selection=library.selection(app.state.journal, name).model_dump(),
                    allow=value.allow.model_dump()) for name, value in library.agents.agents.items()],
                'lineup': library.agents.model_dump(include={'coordinator', 'lead', 'worker', 'reviewers'}),
                'runtimes': {name: value.model_dump(exclude={'env', 'command'}) for name, value in library.runtimes.profiles.items()},
                'capabilities': list(library.capabilities.bundles), 'memories': list(library.memory.collections)}

    @app.post('/api/agents/{agent}/selection')
    async def select(agent: str, value: SelectionInput):
        changes = value.model_dump(exclude_none=True)
        return config.components.select(app.state.journal, agent, changes).model_dump()

    @app.post('/api/chat')
    async def chat(value: ChatInput):
        agent = value.agent or config.components.agents.coordinator
        definition = config.components.agents.require(agent)
        if not value.text.strip():
            raise HTTPException(422, 'Message must contain text')
        if definition.scope == 'direct':
            return await app.state.direct.chat(value.text, value.request_id, value.conversation_id,
                                               runtime=value.runtime, agent=agent)
        conversation_id = chat_id(agent, value.conversation_id)
        event = app.state.journal.event('human-' + value.request_id)
        if event and (event['text'] != value.text or event['conversation_id'] != conversation_id):
            raise HTTPException(409, 'Request ID is already used by different input')
        event = event or ChatEvent(id='human-' + value.request_id, request_id=value.request_id,
            conversation_id=conversation_id, text=value.text, role='user', agent=agent,
            actor=config.identity('Commander'), at=time.time(), runtime=value.runtime).model_dump()
        return await app.state.runtime.chat(event)

    @app.get('/api/chat/{conversation_id}')
    async def conversation(conversation_id: str, agent: str | None = None):
        agent = agent or config.components.agents.coordinator
        definition = config.components.agents.require(agent)
        if definition.scope == 'direct':
            key = 'direct:' + agent + ':' + conversation_id
            events = app.state.direct.events(key)
        else:
            key = 'coordinator:' + chat_id(agent, conversation_id)
            events = app.state.journal.events(chat_id(agent, conversation_id))
        selected = app.state.journal.get('session-policy:' + key, {})
        return {'events': events, 'runtime': selected.get('runtime')}

    @app.get('/api/workers')
    async def workers(query: str = ''):
        return {'workers': app.state.direct.workers(query)}

    @app.post('/api/workers')
    async def new_worker(value: WorkerInput):
        return app.state.direct.create(value.title, value.runtime, value.directory, value.agent)

    @app.get('/api/workers/{identifier}')
    async def worker_history(identifier: str):
        value = app.state.direct.require_worker(identifier)
        return {**value, 'events': app.state.direct.events('worker:' + identifier)}

    @app.post('/api/workers/{identifier}/chat')
    async def worker_chat(identifier: str, value: ChatInput):
        return await app.state.direct.chat(value.text, value.request_id, identifier, worker=True, runtime=value.runtime)

    @app.post('/api/dispatch')
    async def dispatch(value: Dispatch):
        return await app.state.runtime.dispatch(value.task_id, value.node_id, value.agent_name,
            value.actor or config.identity('Commander'), mode=value.mode, forwarded=value.forwarded, runtime=value.runtime)

    @app.post('/api/execute')
    async def execute(value: Execution):
        return await app.state.runtime.execute(value.model_dump())

    @app.get('/api/settings')
    async def settings():
        return dict(node_id=config.node_id, host_name=config.host_name, network_id=config.network_id,
                    advertise_url=config.advertise_url, peers=config.peers, task_url=config.task_url,
                    capacity=config.capacity)

    @app.put('/api/settings')
    async def update_settings(value: Settings):
        nonlocal config
        if app.state.runtime.active:
            raise HTTPException(409, 'Wait for local active tasks before changing capacity')
        proposed = config.model_copy(update={'capacity': value.capacity})
        proposed.save()
        config = proposed
        app.state.cluster.config = app.state.runtime.config = proposed
        return await settings()

    @app.get('/')
    async def index():
        return FileResponse(config.frontend / 'index.html')

    app.mount('/static', StaticFiles(directory=config.frontend), name='static')
    return app
