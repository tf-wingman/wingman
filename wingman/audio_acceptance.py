"""One authorized live service check; never polls Telegram or schedules a real agent."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import re
import shutil
import tempfile
import time

from .audio import AudioError, OpenAITranscriber, run_process
from .store import Store
from .telegram import Telegram

PHRASE = 'Wingman audio check. The blue lantern is ready.'
# A reviewed harness revision gets one attempt under the standing live-credit authorization.
REVISION = 'M-88fcea073468-aiff-wav-v1'


async def spoken_fixture(directory, progress):
    progress('fixture_speech')
    aiff = directory / 'spoken.aiff'
    await run_process('say', '-o', aiff, PHRASE, timeout=20)
    # say's default AIFF is intentionally outside the Telegram decoder's allowlist.
    # Normalize the trusted local speech fixture, without widening accepted uploads.
    progress('fixture_convert')
    source = directory / 'spoken.wav'
    await run_process('ffmpeg', '-nostdin', '-v', 'error', '-threads', '2',
                      '-protocol_whitelist', 'file,pipe', '-format_whitelist', 'aiff',
                      '-i', aiff, '-t', '15', '-vn', '-ac', '1', '-ar', '16000',
                      '-c:a', 'pcm_s16le', source, timeout=30)
    return source


async def verify(config, directory, progress):
    """Real speech + real provider; Telegram ingestion runs only in a disposable store."""
    source = await spoken_fixture(directory, progress)
    progress('isolated_ingress')
    isolated = replace(config, root=directory / 'acceptance', token='', username='audio_acceptance',
                       agents=False, telegram=False, audio_backend='openai', audio_acceptance='')
    store = Store(isolated.root)
    telegram = Telegram(isolated, store)
    # No Telegram endpoint is contacted. Only download is substituted with synthetic speech.
    async def download(media, target):
        shutil.copyfile(source, target)
        target.chmod(0o600)
    telegram.download_audio = download
    telegram.transcriber = OpenAITranscriber(config, progress=progress)
    update = {'update_id': 1, 'message': {'message_id': 1, 'date': 1,
              'chat': {'id': 1, 'type': 'private'},
              'from': {'id': 1, 'username': isolated.username},
              'voice': {'file_id': 'synthetic-acceptance', 'file_unique_id': 'synthetic-acceptance',
                        'duration': 5, 'file_size': source.stat().st_size}}}
    try:
        if not telegram.ingest(update) or telegram.ingest(update):
            raise AudioError('acceptance_dedupe')
        await telegram.process_audio_one()
        row = store.one("select * from telegram_audio where update_id=1")
        if row['state'] != 'done':
            raise AudioError(row['error'] or 'acceptance_ingress')
        if await telegram.process_audio_one():
            raise AudioError('acceptance_dedupe')
        progress('durable_inbox')
        # Reopen the store to prove the inbox and provenance survive a connection restart.
        store.db.close()
        store = Store(isolated.root)
        jobs = store.rows("select * from jobs where dedupe='telegram:1'")
        if len(jobs) != 1 or jobs[0]['agent_id'] != 'Butler' or jobs[0]['kind'] != 'telegram':
            raise AudioError('acceptance_inbox')
        body = json.loads(jobs[0]['body'])
        if (body['source'] != 'authorized_human_telegram' or
                body['audio_transcription']['backend'] != 'openai' or
                not body['audio_transcription']['provenance']):
            raise AudioError('acceptance_provenance')
        text = body['text']
        words = re.findall(r'[a-z]+', text.lower())
        matched = 'the blue lantern is ready' in ' '.join(words)
        progress('complete')
        return {'status': 'passed' if matched else 'phrase_mismatch', 'recognized_text': text[:512],
                'phrase_matched': matched, 'durable_butler_user_inbox': True,
                'provenance': True, 'dedupe': True, 'context': 'isolated_synthetic_acceptance',
                'provider': 'real_openai'}
    finally:
        await telegram.close()
        store.db.close()


async def run_once(config, service_store):
    """At most one attempt for this reviewed revision and standing authorization."""
    authorization = config.audio_acceptance
    attempt = f'audio_acceptance_attempt:{authorization}:{REVISION}'
    if not authorization or service_store.meta(attempt):
        return
    service_store.set_meta(attempt, True)
    service_store.set_meta('audio_acceptance_authorization', authorization)
    evidence = {'stage': 'setup', 'provider_attempted': False}
    def progress(stage, **facts):
        evidence.update(stage=stage, **facts)
        service_store.set_meta('audio_acceptance_result', {
            'status': 'running', 'authorization': authorization, 'revision': REVISION, **evidence})
    progress('setup')
    started = time.monotonic()
    result = {'status': 'interrupted'}
    try:
        # Temp data stays under the service-owned root, not a global temporary directory.
        parent = config.root / 'ProjectTracker/audio-acceptance'
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temp:
            async with asyncio.timeout(240):
                result = await verify(config, Path(temp), progress)
    except AudioError as exc:
        result = {'status': 'failed', 'error': exc.code}
    except TimeoutError:
        result = {'status': 'failed', 'error': 'acceptance_timeout'}
    except asyncio.CancelledError:
        raise
    except Exception:
        result = {'status': 'failed', 'error': 'acceptance_internal'}
    finally:
        result.update(evidence, authorization=authorization, revision=REVISION,
                      seconds=round(time.monotonic() - started, 3))
        service_store.set_meta('audio_acceptance_result', result)
        service_store.event('audio.acceptance', result)
