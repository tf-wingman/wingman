"""Focused ingress tests; all Telegram traffic and speech recognition are doubles."""
import asyncio
import io
import json
from pathlib import Path
import sys
import shutil
from types import SimpleNamespace
import wave

import httpx
import pytest
import pytest_asyncio

from wingman.audio import AudioError, LocalTranscriber, MAX_BYTES, MAX_PENDING, run_process
from wingman.config import Config
from wingman.store import Store
from wingman.telegram import Telegram


def update(n=1, kind='voice', **media):
    return {'update_id': n, 'message': {'message_id': n + 100, 'date': 1234,
            'chat': {'id': 12, 'type': 'private'}, 'from': {'id': 42, 'username': 'operator'},
            'reply_to_message': {'message_id': 55, 'text': 'question'}, 'caption': 'context',
            kind: {'file_id': 'file', 'file_unique_id': 'unique', 'file_size': 400,
                   'duration': 1, 'mime_type': 'audio/wav', **media}}}


def wav_bytes():
    output = io.BytesIO()
    with wave.open(output, 'wb') as audio:
        audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        audio.writeframes(b'\0\0' * 1600)
    return output.getvalue()


@pytest_asyncio.fixture
async def env(tmp_path):
    store = Store(tmp_path)
    telegram = Telegram(Config(root=tmp_path, username='operator', token='DO-NOT-LOG'), store)
    await telegram.http.aclose()
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith('/getFile'):
            return httpx.Response(200, json={'ok': True, 'result': {'file_path': 'voice/file.wav'}})
        return httpx.Response(200, content=wav_bytes())

    telegram.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def transcribe(source, directory):
        with wave.open(str(source)) as audio:
            assert audio.getnframes() == 1600
        assert source.stat().st_mode & 0o777 == 0o600
        assert directory.stat().st_mode & 0o777 == 0o700
        return 'Please check the queue.'

    telegram.transcriber = SimpleNamespace(transcribe=transcribe)
    yield store, telegram, calls
    await telegram.close()
    store.db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['voice', 'audio', 'document'])
async def test_audio_to_user_inbox_metadata_and_dedupe(env, kind):
    s, tg, calls = env
    s.execute('insert into outbox(id,chat_id,text,question_id,state,message_id,created) values(?,?,?,?,?,?,?)',
              ('q', 12, 'Question?', 'question-1', 'sent', 55, 0))
    assert tg.ingest(update(kind=kind))
    assert not tg.ingest(update(kind=kind))
    assert s.one("select count(*) n from jobs where kind='telegram'")['n'] == 0
    assert await tg.process_audio_one()
    body = json.loads(s.one("select body from jobs where dedupe='telegram:1'")['body'])
    assert body['source'] == 'authorized_human_telegram'
    assert body['text'] == 'Please check the queue.'
    assert (body['chat_id'], body['message_id'], body['reply_message_id'], body['date']) == (12, 101, 55, 1234)
    assert body['reply_to']['question_id'] == 'question-1'
    assert body['sender']['id'] == 42 and body['caption'] == 'context'
    assert body['audio_transcription']['kind'] == kind
    assert body['audio_transcription']['file_unique_id'] == 'unique'
    assert not await tg.process_audio_one()
    assert len(calls) == 2
    assert not list(tg.audio_directory().iterdir())
    assert s.one('select state from telegram_audio')['state'] == 'done'
    assert {r['id'].split(':')[-1] for r in s.rows("select id from outbox where id like 'audio:%'")} == {'received', 'transcribing', 'transcribed'}


@pytest.mark.asyncio
async def test_unauthorized_never_downloads_and_operator_change_cancels(env):
    s, tg, calls = env
    msg = update()
    msg['message']['from']['username'] = 'intruder'
    assert not tg.ingest(msg)
    assert 'file_id' not in s.one('select payload from telegram_updates')['payload']
    assert not await tg.process_audio_one()
    tg.ingest(update(2))
    tg.config.username = 'replacement'
    assert await tg.process_audio_one()
    assert s.one('select state from telegram_audio')['state'] == 'cancelled'
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize('media,code', [({'mime_type': 'application/pdf', 'file_name': 'a.pdf'}, 'format'),
    ({'file_size': MAX_BYTES + 1}, 'size'), ({'duration': 301}, 'duration'), ({'duration': 'oops'}, 'format')])
async def test_rejected_formats_and_bounds(env, media, code):
    s, tg, calls = env
    assert tg.ingest(update(kind='document', **media))
    assert s.one('select error from telegram_audio')['error'] == code
    assert not await tg.process_audio_one()
    assert not calls
    assert 'not delivered' in s.one("select text from outbox where id='audio:1:failed'")['text']


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', ['download', 'transcription'])
async def test_retry_restart_recovery_and_continuing_text(env, failure):
    s, tg, calls = env
    original_download, original_transcribe = tg.download_audio, tg.transcriber.transcribe

    async def broken(*args):
        raise AudioError(failure, retry=True)

    if failure == 'download':
        tg.download_audio = broken
    else:
        tg.transcriber.transcribe = broken
    tg.ingest(update())
    await tg.process_audio_one()
    assert s.one('select state,attempts from telegram_audio') == {'state': 'pending', 'attempts': 1}
    text = update(2)
    text['message'].pop('voice')
    text['message']['text'] = '/status'
    assert tg.ingest(text)
    assert json.loads(s.one("select body from jobs where dedupe='telegram:2'")['body'])['text'] == '/status'
    # Simulate a process killed after claiming its next attempt, and private orphan cleanup.
    s.execute("update telegram_audio set state='processing',retry_at=0")
    orphan = tg.audio_directory() / 'attempt-orphan'
    orphan.mkdir()
    (orphan / 'upload').write_bytes(b'private')
    tg.recover_audio()
    assert not orphan.exists()
    tg.download_audio, tg.transcriber.transcribe = original_download, original_transcribe
    await tg.process_audio_one()
    assert s.one('select state,attempts from telegram_audio') == {'state': 'done', 'attempts': 2}
    tg.recover_audio()
    assert not await tg.process_audio_one()
    assert s.one("select count(*) n from jobs where dedupe='telegram:1'")['n'] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('code', ['download', 'transcription', 'empty_transcript', 'backend_unavailable'])
async def test_failure_is_bounded_visible_and_cleans_up(env, code):
    s, tg, calls = env

    async def broken(*args):
        raise AudioError(code, retry=code in {'download', 'transcription'})

    if code == 'download':
        tg.download_audio = broken
    else:
        tg.transcriber.transcribe = broken
    tg.ingest(update())
    for _ in range(4):
        s.execute('update telegram_audio set retry_at=0')
        await tg.process_audio_one()
    row = s.one('select * from telegram_audio')
    assert row['state'] == 'failed' and row['attempts'] <= 3 and row['error'] == code
    assert not s.one("select id from jobs where kind='telegram'")
    assert not list(tg.audio_directory().iterdir())
    assert s.one("select id from outbox where id='audio:1:failed'")
    assert 'DO-NOT-LOG' not in json.dumps(s.rows('select * from events'))


@pytest.mark.asyncio
async def test_stream_enforces_size_and_sanitizes_transport_error(env):
    s, tg, calls = env

    async def info(*args):
        return {'file_path': 'audio/a.wav'}

    tg.api = info
    await tg.http.aclose()
    tg.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b'x' * (MAX_BYTES + 1))))
    tg.ingest(update())
    await tg.process_audio_one()
    assert s.one('select error from telegram_audio')['error'] == 'size'
    assert not list(tg.audio_directory().iterdir())


@pytest.mark.asyncio
async def test_text_is_responsive_while_transcription_waits(env):
    s, tg, calls = env
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow(*args):
        entered.set()
        await release.wait()
        return 'done'

    tg.transcriber.transcribe = slow
    tg.ingest(update())
    task = asyncio.create_task(tg.process_audio_one())
    await asyncio.wait_for(entered.wait(), 2)
    msg = update(2)
    msg['message']['text'] = 'hello'
    msg['message'].pop('voice')
    assert tg.ingest(msg)
    assert s.one("select id from jobs where dedupe='telegram:2'")
    release.set()
    await task


@pytest.mark.asyncio
async def test_local_backend_missing_is_explicit(tmp_path):
    local = LocalTranscriber(Config(root=tmp_path))
    with pytest.raises(AudioError, match='backend_unavailable'):
        await local.transcribe(tmp_path / 'upload', tmp_path)


@pytest.mark.asyncio
async def test_queue_bound_and_transactional_inbox_recovery(env):
    s, tg, calls = env
    for n in range(1, MAX_PENDING + 2):
        tg.ingest(update(n))
    assert s.one('select error from telegram_audio where update_id=?', (MAX_PENDING + 1,))['error'] == 'busy'
    # A storage failure cannot mark done or acknowledge delivery without the inbox entry.
    s.execute("create trigger fail_audio_job before insert on jobs when new.kind='telegram' begin select raise(abort,'disk failure'); end")
    await tg.process_audio_one()
    assert s.one('select state from telegram_audio where update_id=1')['state'] == 'pending'
    assert not s.one("select id from outbox where id='audio:1:transcribed'")
    s.execute('drop trigger fail_audio_job')
    s.execute('update telegram_audio set retry_at=0')
    await tg.process_audio_one()
    assert s.one('select state from telegram_audio where update_id=1')['state'] == 'done'


@pytest.mark.asyncio
async def test_real_restart_and_cancelled_attempt(env):
    s, tg, calls = env
    entered = asyncio.Event()

    async def blocked(*args):
        entered.set()
        await asyncio.Event().wait()

    original = tg.transcriber.transcribe
    tg.transcriber.transcribe = blocked
    tg.ingest(update())
    worker = asyncio.create_task(tg.process_audio_one())
    await asyncio.wait_for(entered.wait(), 2)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker
    assert not list(tg.audio_directory().iterdir())
    assert s.one('select state from telegram_audio')['state'] == 'processing'
    # Use a second connection as a fresh process, not just a re-delivered update.
    reopened = Store(s.root)
    old = tg.s
    try:
        tg.s = reopened
        tg.recover_audio()
        tg.transcriber.transcribe = original
        assert not tg.ingest(update())
        await tg.process_audio_one()
        assert reopened.one('select state from telegram_audio')['state'] == 'done'
        assert reopened.one("select count(*) n from jobs where dedupe='telegram:1'")['n'] == 1
    finally:
        tg.s = old
        reopened.db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['voice', 'audio'])
async def test_real_ffmpeg_and_cli_contract_with_synthetic_audio(env, tmp_path, kind):
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg not installed')
    s, tg, calls = env
    # Stub only speech recognition. Exercise real decoding, CLI arguments, private files,
    # and delivery together. Synthetic silence cannot establish speech accuracy.
    engine = tmp_path / 'whisper-stub'
    engine.write_text('#!' + sys.executable + '\n' + """
import sys, wave
from pathlib import Path
args = sys.argv
with wave.open(args[args.index('-f') + 1]) as source:
    assert source.getframerate() == 16000
    assert source.getnchannels() == 1
    assert source.getnframes() == 1600
assert '-nt' in args and '-otxt' in args
Path(args[args.index('-of') + 1] + '.txt').write_text('STUB: synthetic audio pipeline check')
""")
    engine.chmod(0o700)
    model = tmp_path / 'stub-model'
    model.write_bytes(b'not a speech model')
    tg.config.whisper_bin, tg.config.whisper_model = str(engine), str(model)
    tg.transcriber = LocalTranscriber(tg.config)
    if kind == 'voice':
        # Telegram voice uses Ogg Opus. Encode a tiny local fixture, then decode it through ingress.
        original = tmp_path / 'source.wav'
        original.write_bytes(wav_bytes())
        ogg = tmp_path / 'source.ogg'
        await run_process('ffmpeg', '-nostdin', '-v', 'error', '-i', original,
                          '-c:a', 'libopus', ogg, timeout=5)
        payload = ogg.read_bytes()
        await tg.http.aclose()
        def handler(request):
            if request.url.path.endswith('/getFile'):
                return httpx.Response(200, json={'ok': True, 'result': {'file_path': 'voice/a.ogg'}})
            return httpx.Response(200, content=payload)
        tg.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tg.ingest(update(kind=kind, mime_type='audio/ogg' if kind == 'voice' else 'audio/wav'))
    await tg.process_audio_one()
    row = s.one("select body from jobs where dedupe='telegram:1'")
    assert row is not None, s.one('select * from telegram_audio')
    assert json.loads(row['body'])['text'] == 'STUB: synthetic audio pipeline check'
    assert not list(tg.audio_directory().iterdir())


@pytest.mark.asyncio
async def test_download_transport_exception_is_redacted(env):
    s, tg, calls = env

    def fail(request):
        raise httpx.ReadError('credential URL: ' + str(request.url))

    await tg.http.aclose()
    tg.http = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    tg.ingest(update())
    await tg.process_audio_one()
    assert s.one('select error from telegram_audio')['error'] == 'download'
    for table in ('telegram_audio', 'outbox', 'events'):
        assert 'DO-NOT-LOG' not in json.dumps(s.rows('select * from ' + table))


@pytest.mark.asyncio
async def test_audio_worker_app_lifespan_and_health(tmp_path, monkeypatch):
    from wingman.app import create_app

    async def idle(self):
        await asyncio.Event().wait()

    # Exercise the real audio worker with the service lifespan, without a network poller.
    monkeypatch.setattr(Telegram, 'poll', idle)
    monkeypatch.setattr(Telegram, 'send_loop', idle)
    app = create_app(Config(root=tmp_path, agents=False, telegram=True, username='operator'))
    async with asyncio.timeout(3):
        async with app.router.lifespan_context(app):
            await asyncio.sleep(.01)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                response = await client.get('/health')
                assert response.status_code == 200
                assert response.json()['telegram_audio_error'] is None
            assert app.state.telegram.audio_directory().exists()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['voice', 'audio', 'document'])
async def test_openai_adapter_through_ingress(env, kind):
    from wingman.audio import OpenAITranscriber
    s, tg, _ = env
    tg.config.openai_api_key = 'TEST-CREDENTIAL-NOT-REAL'
    requests = []

    def handler(request):
        requests.append(request)
        assert str(request.url) == 'https://api.openai.com/v1/audio/transcriptions'
        assert request.method == 'POST'
        assert request.headers['authorization'] == 'Bearer TEST-CREDENTIAL-NOT-REAL'
        assert b'name="model"\r\n\r\nwhisper-1' in request.content
        assert b'name="response_format"\r\n\r\njson' in request.content
        assert b'filename="audio.wav"' in request.content and b'RIFF' in request.content
        return httpx.Response(200, json={'text': '  TEST: speech provider double  '})

    tg.transcriber = OpenAITranscriber(tg.config, transport=httpx.MockTransport(handler))
    assert tg.ingest(update(kind=kind))
    assert await tg.process_audio_one()
    body = json.loads(s.one("select body from jobs where dedupe='telegram:1'")['body'])
    assert body['text'] == 'TEST: speech provider double'
    assert body['audio_transcription']['backend'] == 'openai'
    assert body['reply_message_id'] == 55 and body['caption'] == 'context'
    assert not tg.ingest(update(kind=kind))
    assert not await tg.process_audio_one()
    assert len(requests) == 1
    assert not list(tg.audio_directory().iterdir())


@pytest.mark.asyncio
@pytest.mark.parametrize('outcome,code,retry', [
    (401, 'provider_auth', False), (403, 'provider_auth', False),
    (429, 'transcription', True), (500, 'transcription', True),
    (400, 'transcription', False), (302, 'transcription', False),
    ('timeout', 'transcription_timeout', True), ('network', 'transcription', True),
    ('malformed', 'transcription', False), ('large', 'transcription', False),
    ('long_text', 'transcription', False), ('empty', 'empty_transcript', False),
])
async def test_openai_safe_failures(env, outcome, code, retry):
    from wingman.audio import OpenAITranscriber
    s, tg, _ = env
    marker = 'TEST-CREDENTIAL-NOT-REAL'
    tg.config.openai_api_key = marker
    calls = []

    def handler(request):
        calls.append(request)
        if outcome == 'timeout':
            raise httpx.ReadTimeout(marker, request=request)
        if outcome == 'network':
            raise httpx.ConnectError(marker, request=request)
        if outcome == 'malformed':
            return httpx.Response(200, content=marker)
        if outcome == 'large':
            return httpx.Response(200, content=b'x' * 131073)
        if outcome == 'long_text':
            return httpx.Response(200, json={'text': 'x' * 65537})
        if outcome == 'empty':
            return httpx.Response(200, json={'text': ' '})
        return httpx.Response(outcome, content=marker, headers={'location': 'https://example.invalid'})

    tg.transcriber = OpenAITranscriber(tg.config, transport=httpx.MockTransport(handler))
    assert tg.ingest(update())
    for _ in range(3 if retry else 1):
        s.execute('update telegram_audio set retry_at=0')
        assert await tg.process_audio_one()
    row = s.one('select state,error,attempts from telegram_audio')
    assert row == {'state': 'failed', 'error': code, 'attempts': 3 if retry else 1}
    assert len(calls) == row['attempts']
    assert not s.one("select id from jobs where dedupe='telegram:1'")
    assert not list(tg.audio_directory().iterdir())
    for table in ('telegram_audio', 'outbox', 'events'):
        assert marker not in str(s.rows('select * from ' + table))
    assert marker not in repr(tg.config)


@pytest.mark.asyncio
async def test_openai_missing_key_and_bad_selection_startup_safe(tmp_path):
    from wingman.audio import OpenAITranscriber, create_transcriber
    config = Config(root=tmp_path)
    assert isinstance(create_transcriber(config), OpenAITranscriber)
    with pytest.raises(AudioError, match='backend_unavailable'):
        await create_transcriber(config).transcribe(tmp_path / 'absent', tmp_path)
    config.audio_backend = 'unknown'
    with pytest.raises(AudioError, match='backend_unavailable'):
        await create_transcriber(config).transcribe(tmp_path / 'absent', tmp_path)
    config.audio_backend = 'local'
    assert isinstance(create_transcriber(config), LocalTranscriber)


def test_openai_runtime_configuration(tmp_path, monkeypatch):
    import wingman.config as config_module
    monkeypatch.setattr(config_module, 'SOURCE', tmp_path)
    # Configuration loading reads only this isolated test directory.
    monkeypatch.setenv('WINGMAN_HOSTS_FILE', str(tmp_path / 'absent-hosts.json'))
    monkeypatch.setenv('OPENAI_API_KEY', 'TEST-CREDENTIAL-NOT-REAL')
    monkeypatch.setenv('WINGMAN_AUDIO_BACKEND', 'openai')
    monkeypatch.setenv('WINGMAN_OPENAI_TRANSCRIPTION_MODEL', 'gpt-4o-mini-transcribe')
    config = Config.load()
    assert config.openai_api_key == 'TEST-CREDENTIAL-NOT-REAL'
    assert config.audio_backend == 'openai'
    assert config.openai_transcription_model == 'gpt-4o-mini-transcribe'
    assert config.openai_api_key not in repr(config)


@pytest.mark.asyncio
async def test_openai_http_cancellation_keeps_text_responsive(env):
    from wingman.audio import OpenAITranscriber
    s, tg, _ = env
    entered = asyncio.Event()
    stopped = asyncio.Event()

    async def handler(request):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    tg.config.openai_api_key = 'TEST-CREDENTIAL-NOT-REAL'
    tg.transcriber = OpenAITranscriber(tg.config, transport=httpx.MockTransport(handler))
    assert tg.ingest(update())
    task = asyncio.create_task(tg.process_audio_one())
    try:
        await asyncio.wait_for(entered.wait(), 3)
        text = update(n=2)
        del text['message']['voice']
        text['message']['text'] = 'Text while provider is busy'
        assert tg.ingest(text)
        assert s.one("select id from jobs where dedupe='telegram:2'")
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert stopped.is_set()
    assert not list(tg.audio_directory().iterdir())
    assert s.one('select state from telegram_audio')['state'] == 'processing'
    tg.recover_audio()
    assert s.one('select state from telegram_audio')['state'] == 'pending'
    assert not s.one("select id from jobs where dedupe='telegram:1'")


def test_openai_credential_rejected_from_publish(tmp_path):
    import base64
    from wingman.maintenance import GitPublisher
    config = Config(root=tmp_path, openai_api_key='TEST-CREDENTIAL-NOT-REAL')
    artifact = {'accidental.txt': [0o644, base64.b64encode(config.openai_api_key.encode()).decode()]}
    with pytest.raises(ValueError, match='Private material'):
        GitPublisher(tmp_path).audit(artifact, config)
