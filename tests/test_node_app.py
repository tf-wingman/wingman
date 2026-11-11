from fastapi.testclient import TestClient

from wingman.node_app import create_app
from wingman.node_config import NodeConfig


class Session:
    async def run(self, prompt):
        return 'Hello from Butler'
    def __init__(self, *args, **kwargs):
        pass


def test_public_chat_settings_and_cluster_surface(tmp_path, monkeypatch):
    config = NodeConfig(root=tmp_path / 'state', workspace=tmp_path / 'projects', node_id='node-a', host_name='node-a')
    monkeypatch.setenv('WINGMAN_CONFIG', str(tmp_path / 'node.local.json'))
    with TestClient(create_app(config, session_factory=Session)) as client:
        assert client.get('/').status_code == 200
        assert 'Message Butler' in client.get('/').text
        assert client.get('/static/app.js').status_code == 200
        state = client.get('/health').json()
        assert state['service'] == 'wingman'
        assert state['leader_id'] == 'node-a'
        payload = {'request_id': 'request-1', 'conversation_id': 'conversation-1', 'text': 'Hello'}
        first = client.post('/api/chat', json=payload)
        assert first.status_code == 200, first.text
        assert first.json()['reply']['text'] == 'Hello from Butler'
        assert client.post('/api/chat', json=payload).json()['reply'] == first.json()['reply']
        assert client.post('/api/chat', json={**payload, 'text': 'Different'}).status_code == 409
        assert len(client.get('/api/chat/conversation-1').json()['events']) == 2
        assert client.post('/cluster/events/read', json={'network_id': 'wrong', 'ids': []}).status_code == 409
        settings = client.get('/api/settings').json()
        for field in ['node_id', 'host_name']:
            settings.pop(field)
        settings['network_id'] = 'new-network'
        assert client.put('/api/settings', json=settings).status_code == 200
        assert NodeConfig.load().network_id == 'new-network'
        assert client.get('/cluster/hello').json()['network_id'] == 'new-network'


def test_conversation_sync_preserves_ids_and_rejects_conflicting_events(tmp_path):
    config = NodeConfig(root=tmp_path / 'state', workspace=tmp_path / 'work', node_id='node-a')
    with TestClient(create_app(config, session_factory=Session)) as client:
        event = {'id': 'event-1', 'request_id': 'request-1', 'conversation_id': 'conversation-1',
                 'text': 'From a partition', 'role': 'user', 'actor': 'Human@node-b', 'at': 1}
        payload = {'network_id': 'default', 'events': [event]}
        assert client.post('/cluster/events', json=payload).status_code == 200
        assert client.post('/cluster/events', json=payload).status_code == 200
        assert client.get('/cluster/events?network_id=default').json()['ids'] == ['event-1']
        payload['events'][0]['text'] = 'Conflicting event'
        assert client.post('/cluster/events', json=payload).status_code == 409
