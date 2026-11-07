import asyncio
from contextlib import asynccontextmanager
import fcntl
from pathlib import Path
import time
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from .config import Config
from .store import Store
from .runtime import Runtime
from .telegram import Telegram
from .remote_launcher import verify_workspace

STATIC = Path(__file__).parent / 'static'


def create_app(config=None):
    config = config or Config.load()

    @asynccontextmanager
    async def lifespan(app):
        lock_path = config.root / 'ProjectTracker/service.lock'
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = lock_path.open('a+')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise RuntimeError('Another Wingman service owns this root; refusing duplicate Telegram poller') from None
        local = config.hosts.get('mac')
        workspace = Path(local.root) if local else None
        if local:
            verify_workspace(workspace, local.account)
        s = Store(config.root, workspace)
        s.recover()
        s.project_files()
        runtime, telegram = Runtime(config, s), Telegram(config, s)
        if config.telegram:
            telegram.reconcile_operator()
        app.state.store, app.state.runtime, app.state.telegram = s, runtime, telegram
        tasks = []
        try:
            if config.agents:
                try:
                    await runtime.start(wait_for_workers=False)
                except Exception as exc:
                    runtime.error = str(exc)
                    s.event('runtime.start_error', {'error': str(exc)})
                tasks += [asyncio.create_task(runtime.schedule()), asyncio.create_task(runtime.audit()),
                          asyncio.create_task(runtime.reconnect_hosts()), asyncio.create_task(runtime.publish_maintenance()),
                          asyncio.create_task(runtime.apply_interrupts())]
            if config.telegram:
                tasks += [asyncio.create_task(telegram.poll()), asyncio.create_task(telegram.send_loop()),
                          asyncio.create_task(telegram.audio_loop())]
            if config.audio_acceptance:
                from .audio_acceptance import run_once
                tasks.append(asyncio.create_task(run_once(config, s)))
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await runtime.close()
            await telegram.close()
            s.db.close()
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    app = FastAPI(title='Wingman Newman', lifespan=lifespan)

    @app.get('/health')
    async def health():
        r, t, s = app.state.runtime, app.state.telegram, app.state.store
        return {'service': 'wingman-newman', 'codex_online': r.online, 'codex_error': r.error,
                'telegram_online': t.online, 'telegram_error': t.error, 'model': s.meta('model'),
                'telegram_audio_error': t.audio_error,
                'audio_acceptance': s.meta('audio_acceptance_result'),
                'reasoning_effort': config.reasoning_effort,
                'restart_draining': r.restart_draining, 'restart_probe_reply': s.meta('restart_probe_reply'),
                'bot': s.meta('bot_username'), 'active_turns': len(r.active),
                'hosts': s.meta('execution_hosts', {}), 'default_project_host': config.default_project_host,
                'queued_jobs': s.one("select count(*) n from jobs where state='queued'")['n'],
                'heartbeat': s.meta('heartbeat'), 'telegram_last_poll': s.meta('telegram_last_poll'),
                'now': time.time()}

    @app.get('/api/state')
    async def state(project_id: str | None = None):
        return app.state.store.snapshot(project_id)

    @app.get('/api/maintenance')
    async def maintenance(task_id: str | None = None):
        return app.state.runtime.maintenance.board(task_id)

    @app.get('/api/tickets/{ticket_id}')
    async def ticket(ticket_id: str):
        s = app.state.store
        row = s.one('select * from tickets where id=?', (ticket_id,))
        if not row:
            raise HTTPException(404, 'Ticket not found')
        return {**row, 'comments': s.rows('select * from comments where ticket_id=? order by id', (ticket_id,))}

    @app.get('/api/document')
    async def document(project_id: str, path: str):
        s = app.state.store
        try:
            s.document_path(project_id, path)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        row = s.one('select * from documents where project_id=? and path=?', (project_id, path))
        if not row:
            raise HTTPException(404, 'Document not found')
        return row

    @app.get('/')
    async def index():
        return FileResponse(STATIC / 'index.html')

    app.mount('/static', StaticFiles(directory=STATIC), name='static')
    return app
