import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from wingman import audio_reference as credentials
from wingman.audio import AudioError, OpenAITranscriber
from wingman.config import Config
from wingman.settings import apply_settings, read_settings, validate_settings

KEY = 'TEST-CREDENTIAL-NOT-REAL'
FILENAME = 'fixture/ai.conf'


@pytest.fixture
def credential_file(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials.pwd, 'getpwuid', lambda uid: SimpleNamespace(pw_dir=str(tmp_path)))
    path = tmp_path / 'workspace' / FILENAME
    path.parent.mkdir(parents=True)
    path.write_text('[unrelated]\napi_key=IGNORE\n[ai.openai]\napi_key="' + KEY + '"\n')
    return path


def test_selected_reference(credential_file):
    assert credentials.load_key(credentials.REFERENCE, FILENAME) == KEY
    assert KEY not in repr(Config(root=Path('.'), openai_api_key=KEY))


@pytest.mark.parametrize('content', ['', '[other]\napi_key=' + KEY,
    '[ai.openai]\napi_key=\n', '[ai.openai]\napi_key="unterminated',
    '[ai.openai]\napi_key=' + KEY + '\napi_key=' + KEY,
    '[ai.openai]\napi_key=${OTHER_SECRET}'])
def test_invalid_redacted(credential_file, content):
    credential_file.write_text(content)
    with pytest.raises(AudioError) as caught:
        credentials.load_key(credentials.REFERENCE, FILENAME)
    assert str(caught.value) == 'credential_reference_unavailable'
    assert caught.value.__suppress_context__


@pytest.mark.parametrize('component', ['file', 'directory', 'workspace'])
def test_no_symlink(credential_file, component):
    target = credential_file if component == 'file' else credential_file.parent
    if component == 'workspace':
        target = credential_file.parents[1]
    moved = target.with_name(target.name + '-moved')
    target.rename(moved)
    target.symlink_to(moved, target_is_directory=component != 'file')
    with pytest.raises(AudioError):
        credentials.load_key(credentials.REFERENCE, FILENAME)


def test_oversized_and_unknown(credential_file):
    credential_file.write_text('x' * 65537)
    for reference in [credentials.REFERENCE, '/arbitrary/path', '.secret']:
        with pytest.raises(AudioError):
            credentials.load_key(reference, FILENAME)


@pytest.mark.parametrize('filename', ['/outside/ai.conf', '../ai.conf', ''])
def test_credential_path_must_be_inside_workspace(credential_file, filename):
    with pytest.raises(AudioError, match='credential_reference_unavailable'):
        credentials.load_key(credentials.REFERENCE, filename)


def test_reviewed_activation(tmp_path):
    proposal = {'openai_credential_reference': credentials.REFERENCE, 'audio_acceptance': 'M-71a89842edac'}
    baseline, _ = read_settings(tmp_path)
    apply_settings(tmp_path, baseline, proposal, 'test', ['mac'])
    assert read_settings(tmp_path)[1]['settings'] == proposal
    with pytest.raises(ValueError):
        validate_settings({'openai_credential_reference': '/private/path'}, ['mac'])


@pytest.mark.asyncio
async def test_missing_reference_fails_only_audio(tmp_path):
    config = Config(root=tmp_path, openai_credential_reference='unknown')
    adapter = OpenAITranscriber(config)
    with pytest.raises(AudioError, match='credential_reference_unavailable'):
        await adapter.transcribe(tmp_path / 'missing', tmp_path)


def test_config_load_uses_local_audio_activation(tmp_path, monkeypatch):
    import wingman.config as module
    monkeypatch.setattr(module, 'SOURCE', tmp_path)
    monkeypatch.setenv('WINGMAN_HOSTS_FILE', str(tmp_path / 'absent.json'))
    activation = {'openai_credential_reference': credentials.REFERENCE, 'audio_acceptance': 'M-71a89842edac'}
    (tmp_path / '.local').mkdir()
    (tmp_path / '.local/audio-activation.json').write_text(json.dumps(activation))
    monkeypatch.setenv('WINGMAN_OPENAI_CREDENTIAL_FILE', FILENAME)
    config = Config.load()
    assert config.openai_credential_reference == credentials.REFERENCE
    assert config.openai_credential_file == FILENAME
    assert config.audio_acceptance == activation['audio_acceptance']


@pytest.mark.asyncio
async def test_reference_reaches_provider_and_env_override(credential_file, tmp_path, monkeypatch):
    import httpx
    import wingman.audio as audio
    wav = tmp_path / 'audio.wav'
    wav.write_bytes(b'test-audio')
    async def decode(source, directory):
        return wav
    monkeypatch.setattr(audio, 'decode_audio', decode)
    keys = []
    def handler(request):
        keys.append(request.headers['Authorization'])
        return httpx.Response(200, json={'text': 'recognized'})
    config = Config(root=tmp_path, openai_credential_reference=credentials.REFERENCE, openai_credential_file=FILENAME)
    adapter = OpenAITranscriber(config, transport=httpx.MockTransport(handler))
    assert await adapter.transcribe(wav, tmp_path) == 'recognized'
    credential_file.unlink()
    config.openai_api_key = 'EXPLICIT-OVERRIDE-NOT-REAL'
    assert await adapter.transcribe(wav, tmp_path) == 'recognized'
    assert keys == ['Bearer ' + KEY, 'Bearer EXPLICIT-OVERRIDE-NOT-REAL']


@pytest.mark.asyncio
async def test_startup_without_credential_still_healthy(tmp_path):
    import httpx
    from wingman.app import create_app
    app = create_app(Config(root=tmp_path, telegram=False, agents=False,
                            openai_credential_reference='unavailable'))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            assert (await client.get('/health')).status_code == 200
