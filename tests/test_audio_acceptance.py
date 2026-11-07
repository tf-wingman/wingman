"""Acceptance harness regression only; speech and OpenAI network are doubles here."""
from pathlib import Path

import httpx
import pytest

from wingman import audio, audio_acceptance as acceptance
from wingman.config import Config
from wingman.store import Store


@pytest.mark.asyncio
async def test_isolated_actual_ingress_and_one_attempt(tmp_path, monkeypatch):
    calls = []
    async def speech(*args, timeout):
        Path(args[2]).write_bytes(b'synthetic-test-audio')
    async def decode(source, directory):
        assert source.read_bytes() == b'synthetic-test-audio'
        return source
    def provider(request):
        calls.append(request)
        return httpx.Response(200, json={'text': acceptance.PHRASE})
    monkeypatch.setattr(acceptance, 'run_process', speech)
    monkeypatch.setattr(audio, 'decode_audio', decode)
    monkeypatch.setattr(acceptance, 'OpenAITranscriber',
                        lambda config: audio.OpenAITranscriber(config, transport=httpx.MockTransport(provider)))
    config = Config(root=tmp_path, openai_api_key='TEST-NOT-REAL', audio_acceptance='M-71a89842edac')
    store = Store(tmp_path)
    try:
        await acceptance.run_once(config, store)
        result = store.meta('audio_acceptance_result')
        assert result['status'] == 'passed'
        assert result['recognized_text'] == acceptance.PHRASE
        assert result['durable_butler_user_inbox'] and result['provenance'] and result['dedupe']
        assert result['seconds'] >= 0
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
    async def broken(config, directory):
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
