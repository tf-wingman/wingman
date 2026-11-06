"""Run the complete maintenance flow against an isolated local bare Git remote."""
import asyncio
from dataclasses import replace
from pathlib import Path
import subprocess
import time
import uuid

from wingman.config import Config
from wingman.runtime import Runtime
from wingman.store import Store
from wingman.telegram import Telegram

def git(path, *args):
    return subprocess.check_output(['git','-C',str(path),*args], stderr=subprocess.DEVNULL).decode().strip()

async def main():
    prod=Config.load()
    label='maint-'+uuid.uuid4().hex[:8]
    remote=prod.maintenance_host or prod.default_project_host
    if remote not in prod.hosts or not prod.maintenance_python:
        raise RuntimeError('Configure a maintenance host and test interpreter first')
    hosts = {hid: replace(prod.hosts[hid], root=prod.hosts[hid].root+'/.wingman-smoke/'+label)
             for hid in {'mac', remote}}
    root=Path(hosts['mac'].root)
    root.mkdir(parents=True)
    origin,repo=root/'isolated-origin',root/'trusted-checkout'
    origin.mkdir(); repo.mkdir()
    git(origin,'init','--bare','-b','main')
    git(repo,'init','-b','main')
    git(repo,'config','user.name','Wingman Smoke')
    git(repo,'config','user.email','smoke@example.invalid')
    (repo/'README.md').write_text('Isolated Wingman maintenance fixture.\n')
    (repo/'policy.py').write_text('RETRY_FLOOR = 5\n\ndef retry_delay(attempt):\n    return max(RETRY_FLOOR, attempt)\n')
    (repo/'test_policy.py').write_text('from policy import retry_delay\n\ndef test_high_attempt():\n    assert retry_delay(20) == 20\n')
    git(repo,'add','.')
    git(repo,'commit','-m','Create disposable Wingman policy fixture')
    base=git(repo,'rev-parse','HEAD')
    git(repo,'remote','add','origin',str(origin))
    git(repo,'push','origin','main')
    cfg=replace(prod,root=root,token='',hosts=hosts,default_project_host=remote,
                maintenance_repo=repo,maintenance_host=remote,maintenance_require_bootstrap=False)
    s=Store(root)
    r,t=Runtime(cfg,s),Telegram(cfg,s)
    async def api(method,data):
        assert method=='sendMessage'
        return {'message_id':int(time.time()*1000)}
    t.api,t.online=api,True
    loops=[]
    try:
        await r.start()
        assert all(r.host_online.values()),r.host_errors
        assert t.ingest({'update_id':1,'message':{'message_id':1,'date':int(time.time()),'chat':{'id':4,'type':'private'},
            'from':{'id':4,'username':cfg.username},
            'text':'Please change Wingman itself: in this isolated checkout, raise the minimum delay in policy.py to 7 seconds and add regression coverage. Keep the behavior for larger values. Have the independent reviewer test the boundary and sign off only after verification.'}})
        loops=[asyncio.create_task(r.schedule()),asyncio.create_task(r.publish_maintenance()),asyncio.create_task(t.send_loop())]
        print('Isolated maintenance smoke:',label,flush=True)
        last=None
        async with asyncio.timeout(250):
            while True:
                rows=s.rows('select agent_id,kind,state,error from jobs order by created')
                current=s.one('select id,state,revision,error from maintenance_tasks')
                if (rows,current)!=last:
                    print(rows,current,flush=True)
                    last=(rows,current)
                if current and current['state']=='blocked':
                    raise RuntimeError(current['error'] or 'Hunter rejected the proposals')
                if (current and current['state']=='published'
                        and any(j['kind']=='maintenance_notice' and j['state']=='completed' for j in rows)):
                    break
                await asyncio.sleep(.7)
        remote_sha=git(origin,'rev-parse','main')
        assert remote_sha!=base and git(origin,'rev-parse','main^')==base
        assert 'RETRY_FLOOR = 7' in git(origin,'show','main:policy.py')
        assert git(repo,'rev-parse','HEAD')==base
        assert s.one('select decision from maintenance_revisions where task_id=? and number=?',
                     (current['id'],current['revision']))['decision']=='approve'
        assert not s.rows('select * from messages') and not s.rows('select * from tickets')
        print('Real Seeker/Hunter approval published only the sealed revision to disposable main:', remote_sha,flush=True)
    finally:
        for loop in loops:
            loop.cancel()
        await asyncio.gather(*loops,return_exceptions=True)
        await r.close()
        await t.close()
        s.db.close()

if __name__ == '__main__':
    asyncio.run(main())
