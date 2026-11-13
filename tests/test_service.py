import importlib.util
from pathlib import Path


spec = importlib.util.spec_from_file_location('service', Path(__file__).parents[1] / 'scripts/service.py')
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)


def test_service_definitions_keep_runtime_and_instance_configuration_separate(tmp_path):
    config_file = tmp_path / 'node.local.json'
    logs = tmp_path / 'logs'
    python = tmp_path / '.venv/bin/python'
    launchd = service.launchd_configuration(tmp_path, python, 'wingman', 'io.wingman.node', config_file, logs)
    assert launchd['ProgramArguments'] == [str(python), '-m', 'wingman', '--config', str(config_file)]
    assert launchd['StandardOutPath'] == str(logs / 'io.wingman.node.log')
    assert launchd['KeepAlive']
    systemd = service.systemd_configuration(tmp_path, python, 'wingman', 'io.wingman.node', config_file, logs)
    assert f'WorkingDirectory={tmp_path}\n' in systemd
    assert 'Restart=always' in systemd
    assert '--config' in systemd
    assert 'uv run' not in systemd
    assert '%x' not in service.unit_quote('a"b%x').replace('%%x', '')


def test_launchd_replacement_waits_for_old_process_and_registration(monkeypatch):
    from types import SimpleNamespace
    calls = []
    def registered(*args, **kwargs):
        calls.append('check')
        return SimpleNamespace(returncode=0 if calls.count('check') == 1 else 1)
    def liveness(pid, signal):
        if calls.count('check') > 1:
            raise ProcessLookupError
    monkeypatch.setattr(service.subprocess, 'run', registered)
    monkeypatch.setattr(service.os, 'kill', liveness)
    monkeypatch.setattr(service.time, 'sleep', lambda duration: calls.append('wait'))
    service.wait_unloaded('gui/1/io.wingman.node', 123)
    assert calls == ['check', 'wait', 'check']


def test_launchd_installs_a_login_persistent_definition(tmp_path):
    source, installed = tmp_path / 'source', tmp_path / 'LaunchAgents'
    result = service.install_launchd(source, source / '.venv/bin/python', 'wingman',
        'io.wingman.node', source / 'node.local.json', source / 'storage/logs', directory=installed)
    assert result == installed / 'io.wingman.node.plist'
    assert (source / 'storage/logs').is_dir()
    assert result.stat().st_mode & 0o777 == 0o600


def test_service_start_without_configuration_does_not_install_anything(tmp_path):
    import subprocess
    import sys
    result = subprocess.run([sys.executable, str(Path(service.__file__)), 'start'],
                            cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode != 0
    assert '--config and --unit-dir are required' in result.stderr
    assert list(tmp_path.iterdir()) == []
