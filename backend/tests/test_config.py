import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from support import config_for
from wingman.api.app import create_app
from wingman.config import NodeConfig


def test_configuration_is_mandatory_before_any_storage_creation(tmp_path, monkeypatch):
    monkeypatch.delenv('WINGMAN_CONFIG', raising=False)
    with pytest.raises(ValueError, match='Configuration required'):
        create_app()
    result = subprocess.run([sys.executable, '-m', 'wingman'], env=dict(os.environ), cwd=Path(__file__).parents[1], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'Configuration required' in result.stderr
    for data in [{}, {'node_id': 'node-a'}]:
        file = tmp_path / 'invalid.json'
        file.write_text(json.dumps(data))
        with pytest.raises(ValidationError):
            NodeConfig.load(file)
    assert list(tmp_path.iterdir()) == [file]


def test_network_required_and_project_root_cannot_hold_runtime_state(tmp_path):
    config = config_for(tmp_path)
    data = config.model_dump(mode='json')
    for changes in [dict(network_file=str(tmp_path / 'missing.json')),
                    dict(coordinator_workspace=str(config.workspace / 'Wingman')),
                    dict(database=str(config.files / 'node.sqlite')),
                    dict(node_id='unknown')]:
        with pytest.raises(ValidationError):
            NodeConfig(**{**data, **changes})
    network = json.loads(config.network_file.read_text())
    network['nodes'].append(network['nodes'][0])
    config.network_file.write_text(json.dumps(network))
    with pytest.raises(ValidationError, match='Duplicate'):
        NodeConfig.load(config._config_path)


def test_relative_paths_follow_config_and_butler_leaves_project_root_empty(tmp_path, monkeypatch):
    config = config_for(tmp_path)
    file = config._config_path
    data = json.loads(file.read_text())
    for field in ['frontend', 'network_file', 'database', 'lock_file', 'files', 'tmp', 'logs', 'workspace', 'coordinator_workspace', 'runtime_dir', 'memory_database']:
        data[field] = str(getattr(config, field).relative_to(tmp_path))
    file.write_text(json.dumps(data))
    monkeypatch.chdir(tmp_path.parent)
    reloaded = NodeConfig.load(file)
    assert reloaded.database == config.database
    class Session:
        def __init__(self, *args, **kwargs):
            self.cwd = args[5]
        async def run(self, prompt):
            self.cwd.mkdir(parents=True, exist_ok=True)
            (self.cwd / 'scratch.txt').write_text('Wingman working file')
            return 'Hello'
    with TestClient(create_app(reloaded, session_factory=Session)) as client:
        response = client.post('/api/chat', json=dict(request_id='r1', conversation_id='c1', text='Hello'))
        assert response.status_code == 200, response.text
        assert not response.json()['reply']['error'], response.text
    assert list(config.workspace.iterdir()) == []
    assert (config.coordinator_workspace / 'scratch.txt').exists()


def test_invalid_path_types_fail_before_startup(tmp_path):
    config = config_for(tmp_path)
    values = config.model_dump(mode='json')
    for changes in [dict(tmp=None), dict(database=str(tmp_path))]:
        with pytest.raises(ValidationError):
            NodeConfig(**{**values, **changes})


def test_missing_frontend_prevents_storage_creation(tmp_path):
    from support import config_for
    config = config_for(tmp_path)
    values = config.model_dump(mode='json')
    values['frontend'] = str(tmp_path / 'unbuilt')
    with pytest.raises(ValidationError, match='build the frontend'):
        NodeConfig(**values)
    assert not config.database.exists()
    assert not config.files.exists()


@pytest.mark.parametrize('ids', [['123', '123'], ['0'], ['-1'], ['bot'], ['１２３']])
def test_network_rejects_invalid_discord_registry(tmp_path, ids):
    from wingman.config import NetworkConfig
    config = config_for(tmp_path)
    network = json.loads(config.network_file.read_text())
    with pytest.raises(ValidationError, match='Discord bot IDs'):
        NetworkConfig.model_validate({**network, 'discord_bot_ids': ids})


def test_network_exposes_explicit_discord_registry(tmp_path):
    config = config_for(tmp_path)
    assert config.discord_bot_ids == []  # existing deployments remain mention-only
    network = json.loads(config.network_file.read_text())
    network['discord_bot_ids'] = ['123', '456']
    config.network_file.write_text(json.dumps(network))
    assert NodeConfig.load(config._config_path).discord_bot_ids == ['123', '456']
