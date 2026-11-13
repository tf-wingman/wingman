import pytest
import httpx
from support import config_for
from wingman.agents.policy import policy, bind_policy
from wingman.agents.mcp import ToolBridge
from wingman.persistence.journal import Journal


@pytest.mark.parametrize('role,model,effort', [
    ('Butler', 'sol', 'medium'), ('ProductMaster', 'sol', 'medium'), ('TechMaster', 'sol', 'medium'),
    ('CorporateFixer', 'sol', 'high'), ('Seeker', 'sol', 'high'), ('Hunter', 'sol', 'high'),
    ('Worker', 'terra', 'high'), ('Ego', 'terra', 'high'), ('Minion', 'terra', 'high')])
def test_role_defaults_and_runtime_lock(tmp_path, role, model, effort):
    config = config_for(tmp_path)
    selected = policy(config, role)
    assert (selected.backend, selected.model, selected.effort) == ('opencode', 'gpt-6.1-' + model, effort)
    journal = Journal(config.database)
    try:
        assert bind_policy(config, journal, 'owned', role) == selected
        with pytest.raises(ValueError, match='cannot change'):
            bind_policy(config, journal, 'owned', role, 'codex')
        assert bind_policy(config, journal, 'new', role, 'codex').backend == 'codex'
        journal.set('thread:legacy', 'codex-thread')
        assert bind_policy(config, journal, 'legacy', role).backend == 'codex'
    finally:
        journal.close()


@pytest.mark.asyncio
async def test_mcp_bridge_binds_tools_and_requires_capability_token():
    calls = []
    async def callback(name, arguments):
        calls.append((name, arguments))
        return {'bound': True}
    bridge = ToolBridge([{'name': 'owned', 'description': 'Owned tool', 'inputSchema': {'type': 'object'}}], callback)
    try:
        server = await bridge.start()
        async with httpx.AsyncClient(trust_env=False) as client:
            body = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'owned', 'arguments': {}}}
            assert (await client.post(server['url'], json=body)).status_code == 401
            headers = {'Authorization': 'Bearer ' + bridge.token}
            result = (await client.post(server['url'], json=body, headers=headers)).json()['result']
            assert not result.get('isError')
            body['params']['name'] = 'not-owned'
            assert (await client.post(server['url'], json=body, headers=headers)).json()['result']['isError']
            assert calls == [('owned', {})]
    finally:
        await bridge.close()
