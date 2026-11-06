import asyncio
import base64
import json
from pathlib import Path
import subprocess

import pytest

from wingman.config import Config
from wingman.settings import PROPOSAL, read_settings
from wingman.remote_launcher import capture_source, stage_maintenance
from wingman.runtime import Runtime
from wingman.store import Store, dumps


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args], stderr=subprocess.DEVNULL).decode().strip()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    origin, repo, state = (tmp_path / key for key in ('origin', 'repo', 'state'))
    origin.mkdir()
    repo.mkdir()
    git(origin, 'init', '--bare', '-b', 'main')
    git(repo, 'init', '-b', 'main')
    git(repo, 'config', 'user.name', 'Wingman Test')
    git(repo, 'config', 'user.email', 'wingman@example.invalid')
    (repo / 'policy.py').write_text('RETRY_FLOOR = 5\n')
    git(repo, 'add', '.')
    git(repo, 'commit', '-m', 'Base')
    git(repo, 'remote', 'add', 'origin', str(origin))
    git(repo, 'push', 'origin', 'main')
    s = Store(state)
    r = Runtime(Config(root=state, maintenance_repo=repo), s)
    s.set_meta('chat_id', 7)
    j = s.enqueue('Butler', dumps({'source': 'authorized_human_telegram', 'chat_id': 7,
                 'text': 'Adjust Wingman’s retry floor and add regression coverage.'}), kind='telegram')
    assert s.claim_job()['id'] == j['id']
    yield s, r, repo, origin
    s.db.close()


def dispatch(r, call_id='dispatch'):
    return r.tools.call(call_id, 'Butler', 'wm_message', {'room': 'Room1', 'target': 'Seeker', 'body': 'Change retry policy'})


def stage(s, task, base):
    s.execute("update jobs set state='completed' where agent_id='Butler' and state='running'")
    assert s.claim_job()['agent_id'] == 'Seeker'
    s.execute('update maintenance_tasks set base=? where id=?', (base, task['id']))


def review_job(s):
    s.execute("update jobs set state='completed' where agent_id='Seeker' and state='running'")
    assert s.claim_job()['agent_id'] == 'Hunter'


def record_review_check(s, r, exit_code=0):
    actor = s.one("select * from agents where id='Hunter'")
    s.execute("update jobs set turn_id='review-turn' where agent_id='Hunter' and state='running'")
    job = s.one("select id,attempts from jobs where agent_id='Hunter' and state='running'")
    r.maintenance.record_check(actor, 'review-turn',
                               {'type': 'commandExecution', 'id': f'check-{exit_code}', 'exitCode': exit_code,
                                'command': f"python /{job['id']}-{job['attempts']}/check-startup.py",
                                'aggregatedOutput': 'wingman-startup-ok\n'})


@pytest.mark.asyncio
async def test_publish_only_exact_hunter_approved_tree_without_touching_checkout(setup):
    s, r, repo, origin = setup
    base = git(repo, 'rev-parse', 'HEAD')
    task = dispatch(r)
    assert dispatch(r, 'same-human')['id'] == task['id']
    assert not s.rows('select * from messages')
    stage(s, task, base)
    candidate = await r.publisher.source(base)
    candidate['policy.py'] = [0o644, base64.b64encode(b'RETRY_FLOOR = 7\n').decode()]
    assert not await r.publish_one()
    with pytest.raises(ValueError, match='not allowed'):
        r.tools.call('self-approve', 'Seeker', 'wm_maintenance_review',
                     {'digest': 'bad', 'decision': 'approve', 'evidence': 'No independently observed evidence.'})
    revision = r.tools.call('submit', 'Seeker', 'wm_maintenance_submit', {'summary': 'Update retry floor'},
                            prepared=candidate)
    review_job(s)
    assert not await r.publish_one()
    verdict = {'digest': revision['digest'], 'decision': 'approve',
               'evidence': 'Ran regression and adversarial boundary cases; all passed.'}
    with pytest.raises(ValueError, match='must match'):
        r.tools.call('changed-review-tree', 'Hunter', 'wm_maintenance_review', verdict, prepared='bad')
    record_review_check(s, r, exit_code=1)
    with pytest.raises(ValueError, match='startup check'):
        r.tools.call('failed-check', 'Hunter', 'wm_maintenance_review', verdict, prepared=revision['digest'])
    record_review_check(s, r)
    r.tools.call('approve', 'Hunter', 'wm_maintenance_review', verdict, prepared=revision['digest'])
    assert await r.publish_one()
    remote = git(origin, 'rev-parse', 'main')
    assert remote != base and git(origin, 'rev-parse', 'main^') == base
    assert git(origin, 'show', 'main:policy.py') == 'RETRY_FLOOR = 7'
    assert git(repo, 'rev-parse', 'HEAD') == base and (repo / 'policy.py').read_text() == 'RETRY_FLOOR = 5\n'
    assert r.maintenance.board(task['id'])['tasks'][0]['state'] == 'published'
    assert not await r.publish_one()
    assert s.one("select state from jobs where kind='maintenance_notice'")['state'] == 'queued'
    assert not s.rows('select * from messages')
    assert not s.rows('select * from tickets')


@pytest.mark.asyncio
async def test_reject_requires_new_review_and_advanced_main_never_overwritten(setup):
    s, r, repo, origin = setup
    base = git(repo, 'rev-parse', 'HEAD')
    task = dispatch(r)
    stage(s, task, base)
    candidate = await r.publisher.source(base)
    candidate['policy.py'] = [0o644, base64.b64encode(b'RETRY_FLOOR = -1\n').decode()]
    first = r.tools.call('first', 'Seeker', 'wm_maintenance_submit', {'summary': 'First attempt'}, prepared=candidate)
    review_job(s)
    r.tools.call('reject', 'Hunter', 'wm_maintenance_review', {
        'decision': 'reject', 'digest': first['digest'], 'evidence': 'Negative retry delay breaks backoff bounds.'})
    assert not await r.publish_one()
    s.execute("update jobs set state='completed' where agent_id='Hunter' and state='running'")
    assert s.claim_job()['agent_id'] == 'Seeker'
    candidate['policy.py'] = [0o644, base64.b64encode(b'RETRY_FLOOR = 7\n').decode()]
    second = r.tools.call('second', 'Seeker', 'wm_maintenance_submit', {'summary': 'Correct bounds'}, prepared=candidate)
    review_job(s)
    with pytest.raises(ValueError, match='exact sealed'):
        r.tools.call('stale', 'Hunter', 'wm_maintenance_review', {'decision': 'approve', 'digest': first['digest'],
           'evidence': 'The sealed revision passed independent review.'}, prepared=first['digest'])
    record_review_check(s, r)
    r.tools.call('approve-new', 'Hunter', 'wm_maintenance_review', {'decision': 'approve', 'digest': second['digest'],
        'evidence': 'Validated exact boundary and positive backoff.'}, prepared=second['digest'])
    (repo / 'other.py').write_text('# concurrent human work\n')
    git(repo, 'add', '.')
    git(repo, 'commit', '-m', 'Concurrent change')
    git(repo, 'push', 'origin', 'main')
    advanced = git(origin, 'rev-parse', 'main')
    await r.publish_one()
    assert git(origin, 'rev-parse', 'main') == advanced
    assert r.maintenance.board(task['id'])['tasks'][0]['state'] == 'blocked'


@pytest.mark.asyncio
@pytest.mark.parametrize('settings_conflict', [False, True])
async def test_reviewed_local_settings_apply_without_publishing_private_payload(setup, monkeypatch, settings_conflict):
    s, r, repo, origin = setup
    base = git(repo, 'rev-parse', 'HEAD')
    task = dispatch(r)
    stage(s, task, base)
    s.execute('update maintenance_tasks set settings_base=? where id=?', (read_settings(repo)[0], task['id']))
    candidate = await r.publisher.source(base)
    candidate[PROPOSAL] = [0o644, base64.b64encode(b'{"host_heartbeat_seconds":15}').decode()]
    revision = r.tools.call('submit', 'Seeker', 'wm_maintenance_submit', {'summary': 'Propose the reviewed heartbeat'},
                            prepared=candidate)
    review_job(s)
    record_review_check(s, r)
    r.tools.call('approve', 'Hunter', 'wm_maintenance_review', {'decision': 'approve', 'digest': revision['digest'],
        'evidence': 'Validated the heartbeat boundary and confirmed the local-only proposal.'}, prepared=revision['digest'])
    if settings_conflict:
        def changed(*args):
            raise ValueError('Private Wingman settings changed during publication')
        monkeypatch.setattr('wingman.runtime.apply_settings', changed)
    assert await r.publish_one()
    assert git(origin, 'ls-tree', '--name-only', 'main') == 'policy.py'
    assert git(origin, 'rev-parse', 'main^{tree}') == git(repo, 'rev-parse', 'HEAD^{tree}')
    if settings_conflict:
        task = r.maintenance.board(task['id'])['tasks'][0]
        assert task['state'] == 'settings_blocked'
        assert task['commit_sha'] == git(origin, 'rev-parse', 'main')
        assert not (repo / '.local/reviewed-settings.json').exists()
        return
    monkeypatch.setattr('wingman.config.SOURCE', repo)
    monkeypatch.delenv('WINGMAN_HOST_HEARTBEAT_SECONDS', raising=False)
    assert Config.load().host_heartbeat_seconds == 15


@pytest.mark.asyncio
async def test_finished_seeker_draft_reaches_hunter_even_without_tool_handoff(setup):
    s, r, repo, origin = setup
    base = git(repo, 'rev-parse', 'HEAD')
    task = dispatch(r)
    stage(s, task, base)
    seeker = s.one("select * from agents where id='Seeker'")
    job = s.one("select id,attempts from jobs where agent_id='Seeker' and state='running'")
    candidate = await r.publisher.source(base)
    manager = 'scripts/workspace/workspace_manager.py'
    candidate[manager] = [0o755, base64.b64encode((Path(__file__).resolve().parents[1] / manager).read_bytes()).decode()]
    slot = f"{job['id']}-{job['attempts']}"
    stage_maintenance(s.root, slot, {'source': candidate, 'feature': True})
    source = s.root / '.wingman-maintenance' / slot
    subprocess.run([str(source / 'main' / manager), 'create', 'change'], check=True)
    (source / 'a01-change' / 'policy.py').write_text('RETRY_FLOOR = 7\n')
    await r.handoff_finished_source(seeker)
    assert s.one("select state from jobs where agent_id='Hunter'")['state'] == 'queued'
    assert r.maintenance.board(task['id'])['tasks'][0]['state'] == 'review'
    assert git(origin, 'rev-parse', 'main') == base


def test_maintenance_room_and_actions_are_separate(setup):
    s, r, _, _ = setup
    task = dispatch(r)
    args = {'room': 'Room1', 'target': f'Maintenance@{task["id"]}', 'body': 'Keep scope to Wingman.'}
    with pytest.raises(ValueError, match='not allowed'):
        r.tools.call('peer-post', 'ProjectMaster', 'wm_message', args)
    r.tools.call('butler-note', 'Butler', 'wm_message', args)
    assert {m['author'] for m in r.maintenance.board(task['id'])['room']} == {'Butler'}
    status = r.tools.call('team-status', 'ProjectMaster', 'wm_status', {})
    assert 'maintenance' not in status
    assert not any(a['id'] in {'Seeker', 'Hunter'} for a in status['agents'])
    assert not s.rows('select * from messages')


def test_artifact_stage_rejects_secrets_and_symlinks(tmp_path):
    clean = {'ok.py': [0o644, 'eD0xCg=='], 'wingman/hosts.py': [0o644, 'eD0xCg==']}
    with pytest.raises(ValueError, match='Unsafe or private'):
        stage_maintenance(tmp_path, 'job-123456789abc-1', {'source': {**clean, '../bad': [0o644, 'eA==']}})
    assert not (tmp_path / '.wingman-maintenance').exists()
    stage_maintenance(tmp_path, 'job-123456789abc-1', {'source': clean})
    source = tmp_path / '.wingman-maintenance/job-123456789abc-1/source'
    for marker in ('.git', '.codex', '.agents', '.aws'):
        (source / marker).mkdir()
    assert capture_source(source) == clean
    (source / '.git' / 'config').write_text('untrusted')
    with pytest.raises(ValueError, match='Unsafe or private'):
        capture_source(source)
    (source / '.git' / 'config').unlink()
    (source / 'linked').symlink_to(tmp_path)
    with pytest.raises(ValueError, match='symlinks'):
        capture_source(source)
    (source / 'linked').unlink()
    (source / '.secret').write_text('dummy')
    with pytest.raises(ValueError, match='Unsafe or private'):
        capture_source(source)
    (source / '.secret').unlink()
    (source / 'hosts.local.json').write_text('{}')
    with pytest.raises(ValueError, match='Unsafe or private'):
        capture_source(source)


@pytest.mark.asyncio
async def test_corporate_live_intervention_is_bound_and_targets_only_team(setup):
    s, r, _, _ = setup
    fixer = 'CorporateFixer'
    s.agent('ProjectMaster')
    ordinary = s.enqueue('ProjectMaster', 'Existing team work')
    s.execute("update jobs set state='running',turn_id='running-turn' where id=?", (ordinary['id'],))
    s.execute("update agents set thread_id='team-thread' where id='ProjectMaster'")
    control = {'action': 'interrupt', 'job_id': ordinary['id'], 'reason': 'Authorized stop of current team turn'}
    with pytest.raises(ValueError, match='active human'):
        r.tools.call('no-op', fixer, 'wm_corporate_intervene', control)
    routed = r.tools.call('route', 'Butler', 'wm_message',
                         {'target': fixer, 'room': 'Room1', 'body': 'Investigate the live team turn.'})
    s.execute("update jobs set state='running' where id=?", (routed['job_id'],))
    queued = r.tools.call('interrupt', fixer, 'wm_corporate_intervene', control)
    assert queued['state'] == 'pending'
    dispatch(r)
    maintenance = s.one("select id from jobs where kind='maintenance_build'")
    with pytest.raises(ValueError, match='Only project team'):
        r.tools.call('bad-target', fixer, 'wm_corporate_intervene',
                     {'action': 'cancel', 'job_id': maintenance['id'], 'reason': 'Not allowed'})
    with pytest.raises(ValueError, match='no project or room'):
        r.tools.call('bad-room', fixer, 'wm_message', {'room': 'Room2', 'body': 'Not allowed'})
    result = r.tools.call('nudge', fixer, 'wm_corporate_intervene', {
        'action': 'nudge', 'agent_id': 'ProjectMaster', 'reason': 'Check for stuck project jobs.'})
    assert s.one('select kind from jobs where id=?', (result['job_id'],))['kind'] == 'corporate_nudge'
    assert not s.rows('select * from messages')
    seen = []
    class Fake:
        async def rpc(self, method, params, timeout):
            seen.append((method, params))
            return {}
    r.host_online['mac'] = True
    r.clients['mac'] = Fake()
    loop = asyncio.create_task(r.apply_interrupts())
    try:
        async with asyncio.timeout(2):
            while not seen:
                await asyncio.sleep(.01)
        assert seen == [('turn/interrupt', {'threadId': 'team-thread', 'turnId': 'running-turn'})]
        assert s.one('select state from job_interrupts')['state'] == 'applied'
    finally:
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)
