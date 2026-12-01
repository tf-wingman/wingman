from fastapi.testclient import TestClient

from wingman.api.app import create_app
from wingman.config import NodeConfig
from support import config_for


class Session:
    async def run(self, prompt):
        return 'Hello from Wingman'
    def __init__(self, *args, **kwargs):
        pass


def test_public_chat_settings_and_cluster_surface(tmp_path, monkeypatch):
    config = config_for(tmp_path / 'state', workspace=tmp_path / 'projects')
    monkeypatch.setenv('WINGMAN_CONFIG', str(tmp_path / 'node.local.json'))
    with TestClient(create_app(config, session_factory=Session)) as client:
        assert client.get('/').status_code == 200
        assert 'Message Lead' in client.get('/').text
        assert any(value['id'] == 'Wingman' for value in client.get('/api/agents').json()['agents'])
        assert client.get('/static/app.js').status_code == 200
        state = client.get('/health').json()
        assert state['service'] == 'wingman'
        assert state['leader_id'] == 'node-a'
        payload = {'request_id': 'request-1', 'conversation_id': 'conversation-1', 'text': 'Hello'}
        first = client.post('/api/chat', json=payload)
        assert first.status_code == 200, first.text
        assert first.json()['reply']['text'] == 'Hello from Wingman'
        assert client.post('/api/chat', json=payload).json()['reply'] == first.json()['reply']
        assert client.post('/api/chat', json={**payload, 'text': 'Different'}).status_code == 409
        assert len(client.get('/api/chat/conversation-1').json()['events']) == 2
        assert client.post('/cluster/events/read', json={'network_id': 'wrong', 'ids': []}).status_code == 409
        assert client.put('/api/settings', json={'capacity': 3}).status_code == 200
        assert NodeConfig.load(config._config_path).capacity == 3
        assert client.put('/api/settings', json={'network_id': 'new-network', 'capacity': 3}).status_code == 422
        assert client.get('/cluster/hello').json()['network_id'] == 'default'



def test_conversation_sync_preserves_ids_and_rejects_conflicting_events(tmp_path):
    config = config_for(tmp_path / 'state', workspace=tmp_path / 'work')
    with TestClient(create_app(config, session_factory=Session)) as client:
        event = {'id': 'event-1', 'request_id': 'request-1', 'conversation_id': 'conversation-1',
                 'text': 'From a partition', 'role': 'user', 'actor': 'Human@node-b', 'at': 1}
        payload = {'network_id': 'default', 'events': [event]}
        assert client.post('/cluster/events', json=payload).status_code == 200
        assert client.post('/cluster/events', json=payload).status_code == 200
        assert client.get('/cluster/events?network_id=default').json()['ids'] == ['event-1']
        payload['events'][0]['text'] = 'Conflicting event'
        assert client.post('/cluster/events', json=payload).status_code == 409


def test_capacity_update_does_not_hot_reload_network_file(tmp_path):
    import json
    config = config_for(tmp_path)
    with TestClient(create_app(config, session_factory=Session)) as client:
        network = json.loads(config.network_file.read_text())
        network['network_id'] = 'next-network'
        config.network_file.write_text(json.dumps(network))
        assert client.put('/api/settings', json={'capacity': 4}).status_code == 200
        state = client.get('/cluster/hello').json()
        assert state['network_id'] == 'default'
        assert state['capacity'] == 4
    assert NodeConfig.load(config._config_path).network_id == 'next-network'


def test_legacy_and_surface_events_gossip_without_optional_field_conflicts(tmp_path):
    import json
    config = config_for(tmp_path)
    with TestClient(create_app(config, session_factory=Session)) as client:
        legacy = dict(id='legacy', request_id='r1', conversation_id='c1', text='Legacy message',
                      role='user', actor='human', at=1)
        # A pre-upgrade row intentionally lacks additive defaults.
        client.app.state.journal.db.execute('insert into conversations values (?,?)', ('legacy', json.dumps(legacy)))
        payload = {'network_id': config.network_id, 'events': [legacy]}
        assert client.post('/cluster/events', json=payload).status_code == 200
        result = client.post('/api/chat', json=dict(request_id='r2', conversation_id='c2', text='Hello')).json()
        assert client.post('/cluster/events', json={'network_id': config.network_id, 'events': result['events']}).status_code == 200
        assert client.post('/api/chat', json=dict(request_id='r2', conversation_id='c2', text='Hello')).json()['reply'] == result['reply']
