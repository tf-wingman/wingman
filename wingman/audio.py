"""Bounded transcription adapters; no provider bodies or subprocess output logs."""
import asyncio
import json
import httpx
from pathlib import Path
import shutil
import wave

MAX_BYTES = 20 * 1024 * 1024
MAX_SECONDS = 300
MAX_PENDING = 16
EXTENSIONS = {'.ogg', '.oga', '.opus', '.mp3', '.m4a', '.mp4', '.wav', '.flac', '.aac', '.webm'}
MIMES = {'audio/ogg', 'audio/opus', 'audio/mpeg', 'audio/mp4', 'audio/x-m4a',
         'audio/wav', 'audio/x-wav', 'audio/flac', 'audio/aac', 'audio/webm', 'video/mp4'}


class AudioError(Exception):
    def __init__(self, code, retry=False):
        self.code, self.retry = code, retry
        super().__init__(code)


def attachment(message):
    for kind in ('voice', 'audio', 'document'):
        if kind in message:
            return kind, message[kind]
    return None, None


def validate(kind, media):
    if not isinstance(media, dict) or not isinstance(media.get('file_id'), str):
        raise AudioError('format')
    for field in ('file_size', 'duration'):
        value = media.get(field, 0)
        if not isinstance(value, (int, float)) or value < 0:
            raise AudioError('format')
    if media.get('file_size', 0) > MAX_BYTES:
        raise AudioError('size')
    if media.get('duration', 0) > MAX_SECONDS:
        raise AudioError('duration')
    if kind != 'voice' and (media.get('mime_type', '') not in MIMES and
                           Path(media.get('file_name', '')).suffix.lower() not in EXTENSIONS):
        raise AudioError('format')


async def run_process(*argv, timeout):
    process = None
    try:
        process = await asyncio.create_subprocess_exec(*map(str, argv), stdout=asyncio.subprocess.DEVNULL,
                                                       stderr=asyncio.subprocess.DEVNULL)
        async with asyncio.timeout(timeout):
            code = await process.wait()
        if code:
            raise AudioError('transcription', retry=True)
    except FileNotFoundError:
        raise AudioError('backend_unavailable') from None
    except TimeoutError:
        raise AudioError('transcription_timeout', retry=True) from None
    finally:
        if process and process.returncode is None:
            process.kill()
            await process.wait()


async def decode_audio(source, directory):
    if source.stat().st_size > MAX_BYTES:
        raise AudioError('size')
    wav = directory / 'decoded.wav'
    # Decode at most one second beyond the limit so false duration metadata cannot bypass it.
    try:
        await run_process('ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-protocol_whitelist', 'file,pipe',
                          '-format_whitelist', 'ogg,mp3,mov,wav,flac,aac,matroska,webm', '-i', source, '-t', str(MAX_SECONDS + 1), '-vn', '-ac', '1', '-ar', '16000',
                          '-c:a', 'pcm_s16le', wav, timeout=30)
        with wave.open(str(wav)) as audio:
            duration = audio.getnframes() / audio.getframerate()
        if duration > MAX_SECONDS:
            raise AudioError('duration')
        if duration <= 0:
            raise AudioError('format')
    except AudioError as exc:
        if exc.code == 'transcription':
            raise AudioError('format') from None
        raise
    except (wave.Error, EOFError):
        raise AudioError('format') from None
    return wav


class LocalTranscriber:
    """whisper.cpp CLI with an operator-provisioned model; never downloads a model."""
    backend = 'local_whisper_cpp'
    def __init__(self, config):
        self.config = config

    async def transcribe(self, source, directory):
        model = self.config.whisper_model
        engine = self.config.whisper_bin
        if not model or not Path(model).is_file() or not shutil.which(engine) or not shutil.which('ffmpeg'):
            raise AudioError('backend_unavailable')
        wav = await decode_audio(source, directory)
        output = directory / 'transcript'
        await run_process(engine, '-m', model, '-f', wav, '-t', '2', '-l', 'auto', '-nt', '-otxt', '-of', output, timeout=180)
        path = output.with_suffix('.txt')
        if not path.is_file() or path.stat().st_size > 65536:
            raise AudioError('transcription', retry=True)
        text = path.read_text(encoding='utf-8').strip()
        if not text:
            raise AudioError('empty_transcript')
        return text


class OpenAITranscriber:
    """Official transcription endpoint; one HTTP attempt per durable queue attempt."""
    backend = 'openai'

    def __init__(self, config, *, transport=None, progress=None):
        self.config = config
        self.transport = transport
        self.progress = progress or (lambda stage, **facts: None)

    async def transcribe(self, source, directory):
        self.progress('credential_load')
        key = self.config.openai_api_key
        if not key and self.config.openai_credential_reference:
            from .audio_reference import load_key
            key = load_key(self.config.openai_credential_reference, self.config.openai_credential_file)
        if not key:
            raise AudioError('backend_unavailable')
        self.progress('audio_decode')
        wav = await decode_audio(source, directory)
        try:
            # Hard wall-clock bound includes upload, response streaming and pool waits.
            async with asyncio.timeout(180):
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(180, connect=10, pool=10),
                    follow_redirects=False, trust_env=False, transport=self.transport,
                ) as client:
                    with wav.open('rb') as audio:
                        self.progress('provider_upload', provider_attempted=True)
                        async with client.stream(
                            'POST', 'https://api.openai.com/v1/audio/transcriptions',
                            headers={'Authorization': 'Bearer ' + key},
                            data={'model': self.config.openai_transcription_model, 'response_format': 'json'},
                            files={'file': ('audio.wav', audio, 'audio/wav')},
                        ) as response:
                            status = response.status_code
                            self.progress('provider_response', provider_http_status=status)
                            if status in (401, 403):
                                raise AudioError('provider_auth')
                            if status == 429 or status >= 500:
                                raise AudioError('transcription', retry=True)
                            if status != 200:
                                raise AudioError('transcription')
                            content = bytearray()
                            async for chunk in response.aiter_bytes(chunk_size=8192):
                                content.extend(chunk)
                                if len(content) > 131072:
                                    raise AudioError('transcription')
            self.progress('provider_parse')
            payload = json.loads(content)
            text = payload.get('text') if isinstance(payload, dict) else None
            if not isinstance(text, str) or not text.strip():
                raise AudioError('empty_transcript')
            if len(text.encode('utf-8')) > 65536:
                raise AudioError('transcription')
            self.progress('isolated_ingress')
            return text.strip()
        except AudioError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise AudioError('transcription_timeout', retry=True) from None
        except httpx.HTTPError:
            raise AudioError('transcription', retry=True) from None
        except (ValueError, UnicodeError):
            raise AudioError('transcription') from None


def create_transcriber(config):
    if config.audio_backend == 'local':
        return LocalTranscriber(config)
    if config.audio_backend == 'openai':
        return OpenAITranscriber(config)
    # An invalid setting should not prevent Wingman text/startup from working.
    return UnavailableTranscriber()


class UnavailableTranscriber:
    backend = 'unavailable'

    async def transcribe(self, source, directory):
        raise AudioError('backend_unavailable')
