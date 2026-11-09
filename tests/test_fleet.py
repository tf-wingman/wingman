import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from wingman.config import Config
from wingman.hosts import Host
from wingman.prompts import instructions
from wingman.remote_launcher import verify_workspace
from wingman.runtime import Runtime
from wingman.store import Store
from wingman.telegram import Telegram
from wingman.tools import ToolService

TELEGRAM_OPERATOR = 'operator_fixture'


def incoming(uid, name=TELEGRAM_OPERATOR, user=1, stamp=1000, text='Please investigate Codex readiness directly.'):
    return {'update_id': uid, 'message': {'message_id': uid, 'date': stamp, 'text': text,
            'chat': {'type': 'private', 'id': user}, 'from': {'id': user, 'username': name}}}


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path)
    yield s
    s.db.close()


@pytest.mark.asyncio
async def test_configured_operator_replaces_legacy_binding_and_cancels_old_delivery(store, monkeypatch):
    monkeypatch.setattr('wingman.config.SOURCE', store.root)
    monkeypatch.setenv('TELEGRAM_ALLOWED_USERNAME', '@' + TELEGRAM_OPERATOR)
    config = Config.load()
    assert config.username == TELEGRAM_OPERATOR
    old = Telegram(Config(root=store.root, username='previous_operator'), store)
    assert old.ingest(incoming(1, name='previous_operator', user=2))
    # Exercise upgrade from a DB predating the named binding.
    store.execute("delete from meta where key='telegram_bound_username'")
    store.execute("insert into outbox(id,chat_id,text,created) values('old',2,'old reply',1000)")
    tg = Telegram(config, store)
    try:
        tg.reconcile_operator()
        assert store.meta('chat_id') is None
        assert store.one("select state from outbox where id='old'")['state'] == 'cancelled'
        assert store.one("select state from jobs where dedupe='telegram:1'")['state'] == 'cancelled'
        assert not tg.ingest(incoming(2, name='previous_operator', user=2))
        assert tg.ingest(incoming(3))
        assert not tg.ingest(incoming(4, user=3))
        assert store.meta('chat_id') == 1
        tg.reconcile_operator()
        assert store.meta('telegram_user_id') == 1
    finally:
        await old.close()
        await tg.close()


@pytest.mark.asyncio
async def test_silence_uses_actual_delivery_and_is_durable_once_per_latest_message(store, monkeypatch):
    clock = [1599]
    monkeypatch.setattr('wingman.telegram.time.time', lambda: clock[0])
    tg = Telegram(Config(root=store.root, username=TELEGRAM_OPERATOR), store)
    sent = []
    async def api(method, data):
        sent.append(data)
        return {'message_id': len(sent)}
    tg.api, tg.online = api, True
    try:
        assert tg.ingest(incoming(1))
        assert not tg.enqueue_silence_update()
        clock[0] = 1600
        assert tg.enqueue_silence_update()
        assert not tg.enqueue_silence_update()
        assert await tg.send_one()
        assert len(sent) == 1 and sent[0]['chat_id'] == 1 and 'Quick update' in sent[0]['text']
        assert not tg.enqueue_silence_update()
        assert tg.ingest(incoming(2, stamp=1650))
        clock[0] = 2249
        store.execute("insert into outbox(id,chat_id,text,created) values('reply',1,'Normal reply',?)", (clock[0],))
        assert await tg.send_one()
        clock[0] = 2250
        assert not tg.enqueue_silence_update()
        assert tg.ingest(incoming(3, stamp=2250))
        clock[0] = 2850
        assert tg.enqueue_silence_update()
        assert tg.ingest(incoming(4, stamp=2850))
        assert await tg.send_one()
        assert len(sent) == 2
        assert store.one('select state from outbox where fallback_for=3')['state'] == 'cancelled'
    finally:
        await tg.close()


@pytest.mark.asyncio
async def test_send_loop_emits_overdue_update_without_an_agent_turn(store):
    tg = Telegram(Config(root=store.root, username=TELEGRAM_OPERATOR), store)
    delivered = asyncio.Event()
    async def api(method, data):
        assert method == 'sendMessage' and 'Quick update' in data['text']
        delivered.set()
        return {'message_id': 3}
    tg.api, tg.online = api, True
    assert tg.ingest(incoming(1, stamp=int(time.time()) - 601))
    task = asyncio.create_task(tg.send_loop())
    try:
        await asyncio.wait_for(delivered.wait(), 2)
        assert store.one('select state from outbox where fallback_for=1')['state'] == 'sent'
        assert store.one("select state from jobs where kind='telegram'")['state'] == 'queued'
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await tg.close()


@pytest.mark.asyncio
async def test_corporate_private_dispatch_report_and_no_project_channel(store):
    host = Host('linux-worker', '/home/worker/workspace/projects', 2,
                ssh_target='worker@compute.example.invalid', launcher='/runner.py')
    cfg = Config(root=store.root, username=TELEGRAM_OPERATOR,
                 hosts={'mac': Host('mac', str(store.root), 2), host.id: host})
    runtime, tg, t = Runtime(cfg, store), Telegram(cfg, store), ToolService(store)
    args = {'target': 'CorporateFixer@linux-worker', 'room': 'Room1', 'body': 'Check status only'}
    try:
        with pytest.raises(ValueError, match='active human'):
            t.call('no-human', 'Butler', 'wm_message', args)
        assert tg.ingest(incoming(1))
        assert store.claim_job(allowed_hosts=['mac'])['agent_id'] == 'Butler'
        with pytest.raises(ValueError, match='not allowed'):
            t.call('wrong-role', 'ProjectMaster', 'wm_message', args)
        result = t.call('dispatch', 'Butler', 'wm_message', args)
        assert result['delivery'] == 'private'
        assert t.call('repeat', 'Butler', 'wm_message', args)['job_id'] == result['job_id']
        assert store.rows('select * from messages') == []
        job = store.claim_job(allowed_hosts=[host.id])
        assert json.loads(job['body'])['request'] == incoming(1)['message']['text']
        actor = store.one('select * from agents where id=?', (job['agent_id'],))
        prompt = instructions(actor, host.root)
        assert '/mn/courier' in prompt and '~/workspace' in prompt
        with pytest.raises(ValueError, match='no project or room'):
            t.call('fixer-post', actor['id'], 'wm_message', {'room': 'Room2', 'body': 'bad'})
        assert 'messages' in t.call('fixer-read', actor['id'], 'wm_status', {})
        assert all(a['role'] != 'CorporateFixer' for a in t.call('team-read', 'ProjectMaster', 'wm_status', {})['agents'])
        async def ensure(_):
            return 'fixer-thread'
        class Client:
            async def rpc(self, method, params):
                store.execute('update agents set last_message=? where id=?', ('Codex ready', actor['id']))
                runtime.turn_done[(host.id, 'turn')] = {'status': 'completed'}
                return {'turn': {'id': 'turn'}}
        runtime.ensure_thread = ensure
        runtime.clients[host.id] = Client()
        await runtime.run_job(job)
        report = store.one("select * from jobs where kind='corporate_result'")
        assert report['agent_id'] == 'Butler' and 'Codex ready' in report['body']
        assert not store.rows('select * from messages')
    finally:
        await tg.close()


def test_corporate_reads_older_room_messages_without_posting(store):
    for i in range(122):
        store.message('ProjectMaster', f'Note {i}', room='Room1')
    t = ToolService(store)
    args = {'collection': 'messages', 'room': 'Room1', 'offset': 120, 'limit': 1}
    result = t.call('private-read', 'CorporateFixer', 'wm_corporate_read', args)
    assert result['records'][0]['body'] == 'Note 1' and result['next_offset'] == 121
    with pytest.raises(ValueError, match='not allowed'):
        t.call('team-read-private', 'ProjectMaster', 'wm_corporate_read', args)


def test_workspace_verifies_real_account_and_rejects_links(tmp_path, monkeypatch):
    monkeypatch.setattr('wingman.remote_launcher.pwd.getpwuid',
                        lambda _: SimpleNamespace(pw_name='operator', pw_dir=str(tmp_path)))
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    verify_workspace(workspace / 'project', 'operator')
    with pytest.raises(PermissionError, match='unauthorized account'):
        verify_workspace(workspace, 'other')
    (workspace / 'escape').symlink_to(tmp_path)
    with pytest.raises(PermissionError, match='inside'):
        verify_workspace(workspace / 'escape', 'operator')


def test_remote_placement_uses_online_fleet_and_preserves_existing_assignment(store):
    store.set_meta('test_mode', True)
    store.set_meta('default_project_host', 'regular-worker')
    store.set_meta('execution_hosts', {'mac': {'online': True, 'capacity': 2},
        'regular-worker': {'online': True, 'capacity': 6}, 'large-worker': {'online': True, 'capacity': 12}})
    a = store.create_project('first', 'First', 'Work', 12)
    b = store.create_project('second', 'Second', 'Work', 12)
    assert (a['host_id'], b['host_id']) == ('regular-worker', 'large-worker')
    assert store.create_project('first', 'First', 'Work', 12, 'large-worker')['host_id'] == 'regular-worker'
