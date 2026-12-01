import pytest
import httpx
from support import config_for
from wingman.application.policy import policy, bind_policy
from wingman.capabilities.mcp import ToolBridge
from wingman.persistence.journal import Journal


@pytest.mark.parametrize('name', ['Wingman', 'ProductManager', 'TechnicalManager', 'ProjectManager', 'Operator', 'Worker', 'Lead'])
def test_definition_selects_profile_and_conversation_pins_it(tmp_path, name):
    config = config_for(tmp_path)
    definition = config.components.agents.require(name)
    selected = policy(config, name)
    profile = config.components.runtimes.profiles[definition.runtime]
    assert (selected.runtime, selected.backend, selected.model, selected.effort) == (
        definition.runtime, profile.backend, profile.model, profile.effort)
    journal = Journal(config.database)
    try:
        assert bind_policy(config, journal, 'owned', name) == selected
        with pytest.raises(ValueError, match='cannot change'):
            bind_policy(config, journal, 'owned', name, 'codex-worker')
        assert bind_policy(config, journal, 'new', name, 'codex-worker').backend == 'codex'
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


@pytest.mark.parametrize('role', ['Seeker', 'Hunter', 'Minion', 'Ego', 'Butler', 'ProductMaster', 'TechMaster', 'CorporateFixer'])
def test_removed_names_are_absent_from_default_lineup(tmp_path, role):
    with pytest.raises(ValueError, match='Unknown agent'):
        policy(config_for(tmp_path), role)
