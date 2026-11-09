"""Focused acceptance regression; real speech/container check, no OpenAI network."""
from pathlib import Path
import shutil

import httpx
import pytest

from wingman import audio, audio_acceptance as acceptance
from wingman.config import Config
from wingman.store import Store


@pytest.mark.asyncio
async def test_isolated_actual_ingress_and_one_attempt(tmp_path, monkeypatch):
    calls = []
    async def speech(directory, progress):
        source = directory / 'spoken.wav'
        source.write_bytes(b'synthetic-test-audio')
        return source
    async def decode(source, directory):
        assert source.read_bytes() == b'synthetic-test-audio'
        return source
    def provider(request):
        calls.append(request)
        return httpx.Response(200, json={'text': acceptance.PHRASE})
    monkeypatch.setattr(acceptance, 'spoken_fixture', speech)
    monkeypatch.setattr(audio, 'decode_audio', decode)
    monkeypatch.setattr(acceptance, 'OpenAITranscriber',
                        lambda config, **kw: audio.OpenAITranscriber(config, transport=httpx.MockTransport(provider), **kw))
    config = Config(root=tmp_path, openai_api_key='TEST-NOT-REAL', audio_acceptance='M-71a89842edac')
    store = Store(tmp_path)
    try:
        await acceptance.run_once(config, store)
        result = store.meta('audio_acceptance_result')
        assert result['status'] == 'passed'
        assert result['recognized_text'] == acceptance.PHRASE
        assert result['durable_butler_user_inbox'] and result['provenance'] and result['dedupe']
        assert result['seconds'] >= 0
        assert result['stage'] == 'complete' and result['provider_attempted']
        assert result['provider_http_status'] == 200
        assert not store.rows('select * from jobs')
        assert not store.rows('select * from telegram_updates')
        assert not store.rows('select * from outbox')
        await acceptance.run_once(config, store)
        assert len(calls) == 1
        assert not list((tmp_path / 'ProjectTracker/audio-acceptance').iterdir())
    finally:
        store.db.close()


@pytest.mark.asyncio
async def test_failed_attempt_redacted_not_repeated(tmp_path, monkeypatch):
    calls = []
    async def broken(config, directory, progress):
        calls.append(True)
        raise RuntimeError('SENSITIVE-DO-NOT-REPORT')
    monkeypatch.setattr(acceptance, 'verify', broken)
    config = Config(root=tmp_path, audio_acceptance='M-71a89842edac')
    store = Store(tmp_path)
    try:
        await acceptance.run_once(config, store)
        await acceptance.run_once(config, store)
        assert len(calls) == 1
        assert store.meta('audio_acceptance_result')['error'] == 'acceptance_internal'
        assert 'SENSITIVE' not in str(store.rows('select * from events'))
    finally:
        store.db.close()


@pytest.mark.asyncio
async def test_real_spoken_aiff_rejected_then_normalized(tmp_path, monkeypatch):
    """Real local speech/ffmpeg; only the macOS speech command and network are replaced."""
    if not shutil.which('ffmpeg') or not shutil.which('espeak'):
        pytest.skip('requires local ffmpeg and espeak')
    original_process = acceptance.run_process
    rejected = []

    async def speech_command(*args, timeout):
        if args[0] != 'say':
            return await original_process(*args, timeout=timeout)
        # espeak has a small output-path buffer; keep its test-only filename short.
        wav = tmp_path / 'espeak.wav'
        await original_process('espeak', '-w', wav, args[3], timeout=20)
        await original_process('ffmpeg', '-nostdin', '-v', 'error', '-i', wav,
                               args[2], timeout=20)
        # This is the old harness's exact failing path, before any HTTP request.
        before = tmp_path / 'before'
        before.mkdir()
        with pytest.raises(audio.AudioError, match='^format$'):
            await audio.decode_audio(Path(args[2]), before)
        rejected.append(True)

    calls = []
    def provider(request):
        calls.append(True)
        assert b'filename="audio.wav"' in request.content
        return httpx.Response(200, json={'text': acceptance.PHRASE})

    monkeypatch.setattr(acceptance, 'run_process', speech_command)
    monkeypatch.setattr(acceptance, 'OpenAITranscriber',
                        lambda config, **kw: audio.OpenAITranscriber(config, transport=httpx.MockTransport(provider), **kw))
    config = Config(root=tmp_path, openai_api_key='TEST-NOT-REAL', audio_acceptance='M-71a89842edac')
    store = Store(tmp_path)
    # An older failed attempt under the standing authorization must allow this reviewed revision.
    store.set_meta('audio_acceptance_authorization', config.audio_acceptance)
    store.set_meta('audio_acceptance_result', {'status': 'failed', 'error': 'format'})
    try:
        await acceptance.run_once(config, store)
        result = store.meta('audio_acceptance_result')
        assert rejected == [True] and calls == [True], result
        assert result['status'] == 'passed' and result['durable_butler_user_inbox']
        assert result['revision'] == acceptance.REVISION
        await acceptance.run_once(config, store)
        assert calls == [True]
    finally:
        store.db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('failure,stage,error,attempted,status', [
    ('speech', 'fixture_speech', 'backend_unavailable', False, None),
    ('convert', 'fixture_convert', 'transcription', False, None),
    ('credential', 'credential_load', 'credential_reference_unavailable', False, None),
    ('decode', 'audio_decode', 'format', False, None),
    ('auth', 'provider_response', 'provider_auth', True, 401),
    ('server', 'provider_response', 'transcription', True, 503),
    ('parse', 'provider_parse', 'transcription', True, 200),
])
async def test_redacted_stage_and_single_provider_attempt(tmp_path, monkeypatch, failure, stage, error, attempted, status):
    calls = []
    async def process(*args, timeout):
        if args[0] == 'say' and failure == 'speech':
            raise audio.AudioError('backend_unavailable')
        if args[0] == 'ffmpeg' and failure == 'convert':
            raise audio.AudioError('transcription', retry=True)
        Path(args[2] if args[0] == 'say' else args[-1]).write_bytes(b'fixture')
    async def decode(source, directory):
        if failure == 'decode':
            raise audio.AudioError('format')
        return source
    def credential(reference, filename):
        raise audio.AudioError('credential_reference_unavailable')
    def provider(request):
        calls.append(True)
        return httpx.Response(status, content=b'SENSITIVE-INVALID-JSON')
    monkeypatch.setattr(acceptance, 'run_process', process)
    monkeypatch.setattr(audio, 'decode_audio', decode)
    from wingman import audio_reference
    monkeypatch.setattr(audio_reference, 'load_key', credential)
    monkeypatch.setattr(acceptance, 'OpenAITranscriber',
                        lambda config, **kw: audio.OpenAITranscriber(config, transport=httpx.MockTransport(provider), **kw))
    config = Config(root=tmp_path, audio_acceptance='M-71a89842edac',
                    openai_api_key='' if failure == 'credential' else 'TEST-NOT-REAL',
                    openai_credential_reference=audio_reference.REFERENCE)
    store = Store(tmp_path)
    try:
        await acceptance.run_once(config, store)
        await acceptance.run_once(config, store)
        result = store.meta('audio_acceptance_result')
        assert result['status'] == 'failed'
        assert (result['stage'], result['error'], result['provider_attempted']) == (stage, error, attempted)
        assert result.get('provider_http_status') == status
        assert len(calls) == int(attempted)
        assert 'SENSITIVE' not in str(store.rows('select * from events'))
        assert 'TEST-NOT-REAL' not in str(result)
    finally:
        store.db.close()
