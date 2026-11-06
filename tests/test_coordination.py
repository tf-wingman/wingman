import json
import asyncio
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from wingman.config import Config
from wingman.app import create_app
from wingman.store import Store
from wingman.tools import ToolService, telegram_chunks
from wingman.telegram import Telegram, TelegramAPIError
from wingman.runtime import Runtime


@pytest.fixture
def env(tmp_path):
    s = Store(tmp_path)
    s.set_meta('test_mode', True)
    t = ToolService(s)
    t.call('new', 'ProjectMaster', 'wm_project_create',
           {'slug': 'alpha', 'name': 'Alpha', 'request': 'Build a useful app', 'chat_id': 12})
    yield s, t
    s.db.close()


def call(t, actor, tool_name, **kwargs):
    import uuid
    return t.call(uuid.uuid4().hex, actor, tool_name, kwargs)


def ticket(t, key, role='BackendCoder', deps=None, paths=None):
    return call(t, 'alpha/TechMaster/1', 'wm_ticket_create', project_id='alpha', key=key,
                title=key, role=role, description='Implement behavior', acceptance='Run integrated check',
                dependencies=deps or [], paths=paths or [key])


def test_project_registration_replay_and_projection(env):
    s, t = env
    args = {'slug': 'alpha', 'name': 'Alpha', 'request': 'Build a useful app', 'chat_id': 12}
    first = t.call('new', 'ProjectMaster', 'wm_project_create', args)
    assert first['id'] == 'alpha'
    assert len(s.rows('select * from projects')) == 1
    assert len(s.rows("select * from jobs where kind='discovery'")) == 1
    assert (s.root / 'alpha/DIRECTIVES/SCOPES/REQUEST.md').exists()
    assert (s.root / 'Communication/Room1/messages.md').exists()
    # The database projection recovers a missing mirror after a crash.
    path = s.root / 'alpha/DIRECTIVES/SCOPES/REQUEST.md'
    path.unlink()
    s.project_files()
    assert 'useful app' in path.read_text()


def test_document_version_conflicts_and_traversal(env):
    s, t = env
    args = dict(project_id='alpha', action='write', path='DIRECTIVES/SPECS/API.md', content='v1', expected_version=0)
    assert call(t, 'alpha/TechMaster/1', 'wm_document', **args)['version'] == 1
    with pytest.raises(ValueError, match='Version conflict'):
        call(t, 'alpha/TechMaster/1', 'wm_document', **{**args, 'content': 'overwrite'})
    assert (s.root / 'alpha/DIRECTIVES/SPECS/API.md').read_text() == 'v1'
    for path in ['DIRECTIVES/../../escape.md', '../escape.md', '/tmp/a.md', 'DIRECTIVES/x.txt']:
        with pytest.raises(ValueError):
            s.document_path('alpha', path)
    (s.root / 'alpha/DIRECTIVES/link').symlink_to(s.root, target_is_directory=True)
    with pytest.raises(ValueError):
        s.document_path('alpha', 'DIRECTIVES/link/escape.md')


def test_failed_tool_rolls_back_side_effects(env):
    s, t = env
    before = len(s.rows('select * from jobs'))
    with pytest.raises(ValueError):
        call(t, 'alpha/ProductMaster/1', 'wm_message', project_id='alpha', room='Room1', target='missing', body='lost')
    assert len(s.rows('select * from jobs')) == before
    assert not s.one("select id from messages where body='lost'")


def test_role_and_project_isolation(env):
    s, t = env
    call(t, 'ProjectMaster', 'wm_project_create', slug='beta', name='Beta', request='Other', chat_id=12)
    with pytest.raises(ValueError, match='another project'):
        call(t, 'alpha/ProductMaster/1', 'wm_project_update', project_id='beta', status='building', summary='wrong')
    with pytest.raises(ValueError, match='Cross-project'):
        call(t, 'alpha/TechMaster/1', 'wm_message', project_id='alpha', room='Room2', target='beta/TechMaster/1', body='wrong')
    s.agent('BackendCoder', 'alpha')
    with pytest.raises(ValueError, match='not allowed'):
        call(t, 'alpha/BackendCoder/1', 'wm_message', room='Room1', target='Butler', body='skip master')
    with pytest.raises(ValueError, match='not allowed'):
        call(t, 'alpha/BackendCoder/1', 'wm_telegram', chat_id=12, text='wrong')


def test_question_answer_is_correlated_durable_and_wakes_owner(env):
    s, t = env
    q = call(t, 'alpha/ProductMaster/1', 'wm_question', project_id='alpha', context='Assessment', questions='Which users?')
    again = call(t, 'alpha/ProductMaster/1', 'wm_question', project_id='alpha', context='Assessment', questions='Which users?')
    assert q['id'] == again['id']
    assert s.one("select status from projects where id='alpha'")['status'] == 'awaiting_user'
    call(t, 'Butler', 'wm_question_answer', question_id=q['id'], answer='Staff only')
    assert s.one('select answer from questions where id=?', (q['id'],))['answer'] == 'Staff only'
    assert s.one("select status from projects where id='alpha'")['status'] == 'discovery'
    assert s.one("select id from jobs where agent_id='alpha/ProductMaster/1' and body like '%Staff only%'")


def test_dependencies_ownership_evidence_and_specialist_instances(env):
    s, t = env
    backend = ticket(t, 'API', paths=['backend'])
    other = ticket(t, 'API2', paths=['backend/routes'])
    frontend = ticket(t, 'UI', role='FrontendCoder', paths=['frontend'])
    qa = ticket(t, 'QA', role='TestMaster', deps=['API', 'UI'], paths=['tests'])
    call(t, 'alpha/TechMaster/1', 'wm_ticket_dispatch', ticket_id=backend['id'])
    call(t, 'alpha/TechMaster/1', 'wm_ticket_dispatch', ticket_id=frontend['id'])
    with pytest.raises(ValueError, match='overlaps'):
        call(t, 'alpha/TechMaster/1', 'wm_ticket_dispatch', ticket_id=other['id'])
    with pytest.raises(ValueError, match='Dependency'):
        call(t, 'alpha/TechMaster/1', 'wm_ticket_dispatch', ticket_id=qa['id'])
    with pytest.raises(ValueError, match='assigned worker'):
        call(t, 'alpha/FrontendCoder/1', 'wm_ticket_update', ticket_id=backend['id'], status='in_progress', comment='steal')
    call(t, 'alpha/BackendCoder/1', 'wm_ticket_update', ticket_id=backend['id'], status='in_progress', comment='Starting')
    with pytest.raises(ValueError, match='evidence'):
        call(t, 'alpha/BackendCoder/1', 'wm_ticket_update', ticket_id=backend['id'], status='review', comment='Done')
    call(t, 'alpha/BackendCoder/1', 'wm_ticket_update', ticket_id=backend['id'], status='review', comment='Ready', evidence='pytest: 5 passed')
    call(t, 'alpha/TechMaster/1', 'wm_ticket_update', ticket_id=backend['id'], status='done', comment='Accepted', evidence='Reviewed pytest output')
    call(t, 'alpha/TechMaster/1', 'wm_spawn', project_id='alpha', role='BackendCoder', instance='2')
    dispatched = call(t, 'alpha/TechMaster/1', 'wm_ticket_dispatch', ticket_id=other['id'], agent_id='alpha/BackendCoder/2')
    assert dispatched['assignee'] == 'alpha/BackendCoder/2'


def test_project_acceptance_gate(env):
    _, t = env
    with pytest.raises(ValueError, match='All implementation'):
        call(t, 'alpha/ProductMaster/1', 'wm_project_update', status='completed', summary='Premature')
    with pytest.raises(ValueError, match='not allowed'):
        call(t, 'alpha/TechMaster/1', 'wm_project_update', status='completed', summary='Wrong owner')


def test_job_claims_serialize_agent_but_allow_parallel_projects(env):
    s, t = env
    call(t, 'ProjectMaster', 'wm_project_create', slug='beta', name='Beta', request='Other', chat_id=12)
    s.enqueue('Butler', 'a')
    s.enqueue('Butler', 'b')
    jobs = [s.claim_job(), s.claim_job(), s.claim_job()]
    assert len({j['agent_id'] for j in jobs}) == 3
    assert s.one("select count(*) n from jobs where agent_id='Butler' and state='running'")['n'] == 1
    assert {'alpha/ProductMaster/1', 'beta/ProductMaster/1'} <= {j['agent_id'] for j in jobs}


def test_restart_recovery_and_uncertain_outbox(env):
    s, _ = env
    job = s.claim_job()
    s.execute("insert into outbox(id,chat_id,text,state,created) values('out',12,'maybe sent','sending',0)")
    s.recover()
    recovered = s.one('select * from jobs where id=?', (job['id'],))
    assert recovered['state'] == 'queued'
    assert 'previous attempt interrupted' in recovered['body']
    assert s.one("select state from outbox where id='out'")['state'] == 'uncertain'
    s.execute("update jobs set state='running',attempts=3 where id=?", (job['id'],))
    s.recover()
    assert s.one('select state from jobs where id=?', (job['id'],))['state'] == 'failed'


def update(update_id, username='test_operator', user_id=42, text='Build something', reply=None):
    return {'update_id': update_id, 'message': {'message_id': update_id + 100, 'from': {'id': user_id, 'username': username},
            'chat': {'id': 12, 'type': 'private'}, 'text': text, **({'reply_to_message': reply} if reply else {})}}

@pytest.mark.asyncio
async def test_telegram_requires_configured_operator(env):
    s, _ = env
    tg = Telegram(Config(root=s.root, token='test-token'), s)
    try:
        with pytest.raises(RuntimeError, match='TELEGRAM_ALLOWED_USERNAME'):
            await tg.check()
        assert not tg.ingest(update(1, username=''))
        assert s.meta('telegram_user_id') is None
    finally:
        await tg.close()


@pytest.mark.asyncio
async def test_telegram_authorization_atomic_ingress_dedupe_and_reply_context(env):
    s, t = env
    tg = Telegram(Config(root=s.root, username='test_operator'), s)
    try:
        assert not tg.ingest(update(1, username='intruder', text='private intrusion'))
        assert 'private intrusion' not in s.one('select payload from telegram_updates where id=1')['payload']
        assert tg.ingest(update(2))
        assert not tg.ingest(update(2))
        assert not tg.ingest(update(3, user_id=43))
        assert s.meta('telegram_offset') == 4
        assert len(s.rows("select * from jobs where kind='telegram'")) == 1
        q = call(t, 'alpha/ProductMaster/1', 'wm_question', project_id='alpha', context='ctx', questions='Who?')
        out = call(t, 'Butler', 'wm_telegram', chat_id=12, text='Question', question_id=q['id'])
        s.execute("update outbox set state='sent',message_id=55 where id=?", (out['outbox_ids'][0],))
        tg.ingest(update(4, text='Staff', reply={'message_id': 55}))
        body = json.loads(s.one("select body from jobs where dedupe='telegram:4'")['body'])
        assert body['reply_to']['question_id'] == q['id']
        with pytest.raises(ValueError, match='authorized'):
            call(t, 'Butler', 'wm_telegram', chat_id=999, text='wrong destination')
    finally:
        await tg.close()


@pytest.mark.asyncio
async def test_outbound_timeout_is_not_blindly_retried(env):
    s, t = env
    s.set_meta('chat_id', 12)
    call(t, 'Butler', 'wm_telegram', chat_id=12, text='Hello')
    tg = Telegram(Config(root=s.root, username='test_operator'), s)
    async def failed(*_):
        raise RuntimeError('send timeout')
    tg.api = failed
    try:
        assert await tg.send_one()
        assert not await tg.send_one()
        assert s.one('select state from outbox')['state'] == 'uncertain'
    finally:
        await tg.close()


@pytest.mark.asyncio
async def test_explicit_rate_limit_rejection_retries_only_after_deadline(env):
    s, t = env
    s.set_meta('chat_id', 12)
    call(t, 'Butler', 'wm_telegram', chat_id=12, text='Hello')
    tg = Telegram(Config(root=s.root, username='test_operator'), s)
    attempts = []
    async def api(*_):
        attempts.append(1)
        if len(attempts) == 1:
            raise TelegramAPIError('sendMessage', 429, 'Too Many Requests', retry_after=2)
        return {'message_id': 99}
    tg.api = api
    try:
        assert await tg.send_one()
        assert s.one('select state from outbox')['state'] == 'pending'
        assert not await tg.send_one()
        assert len(attempts) == 1
        s.set_meta('telegram_send_after', 0)
        assert await tg.send_one()
        assert s.one('select state,message_id from outbox') == {'state': 'sent', 'message_id': 99}
        assert s.one('select error from outbox')['error'] is None
    finally:
        await tg.close()


@pytest.mark.asyncio
async def test_ingress_transaction_does_not_advance_offset_if_job_insert_fails(env):
    s, _ = env
    tg = Telegram(Config(root=s.root, username='test_operator'), s)
    s.execute("create trigger fail_inbox before insert on jobs when new.kind='telegram' begin select raise(abort,'injected disk failure'); end")
    try:
        with pytest.raises(Exception, match='injected disk failure'):
            tg.ingest(update(91))
        assert s.meta('telegram_offset') is None
        assert s.meta('telegram_user_id') is None
        assert s.one('select id from telegram_updates where id=91') is None
        s.execute('drop trigger fail_inbox')
        assert tg.ingest(update(91))
        assert s.meta('telegram_offset') == 92
    finally:
        await tg.close()


def test_unicode_telegram_chunking():
    text = ('Mortgage 🏡 and analytics\n' * 600)
    chunks = telegram_chunks(text)
    assert ''.join(chunks) == text
    assert all(len(c.encode('utf-16-le')) // 2 <= 3500 for c in chunks)


@pytest.mark.asyncio
async def test_scheduler_keeps_a_human_response_slot_under_worker_load(env):
    s, _ = env
    s.execute('delete from jobs')
    for instance in ['1', '2', '3', '4']:
        a = s.agent('BackendCoder', 'alpha', instance)
        s.enqueue(a['id'], 'long-running synthetic worker', 'alpha')
    runtime = Runtime(Config(root=s.root, concurrency=3), s)
    runtime.online = True
    started = []
    gate = asyncio.Event()
    async def run(job):
        started.append(job['agent_id'])
        await gate.wait()
    runtime.run_job = run
    scheduler = asyncio.create_task(runtime.schedule())
    try:
        async with asyncio.timeout(2):
            while len(started) < 2:
                await asyncio.sleep(.01)
        await asyncio.sleep(.35)
        assert len(started) == 2  # A third long worker cannot consume Butler's capacity.
        s.enqueue('Butler', 'actual human ingress fixture')
        async with asyncio.timeout(2):
            while 'Butler' not in started:
                await asyncio.sleep(.01)
        assert len(started) == 3
    finally:
        scheduler.cancel()
        await asyncio.gather(scheduler, return_exceptions=True)
        for task in list(runtime.active):
            task.cancel()
        await asyncio.gather(*runtime.active, return_exceptions=True)


def test_http_tracker_and_documents(tmp_path):
    config = Config(root=tmp_path, agents=False, telegram=False)
    with TestClient(create_app(config)) as client:
        assert client.get('/').status_code == 200
        assert 'WINGMAN' in client.get('/').text
        assert client.get('/static/app.js').status_code == 200
        assert client.get('/health').json()['service'] == 'wingman-newman'
        assert {a['id'] for a in client.get('/api/state').json()['agents']} == {
            'Butler', 'ProjectMaster', 'CorporateFixer'}
        assert client.get('/api/tickets/missing').status_code == 404
        assert client.get('/api/document', params={'project_id': '../escape', 'path': '../../x'}).status_code == 400
