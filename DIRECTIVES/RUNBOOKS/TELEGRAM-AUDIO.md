# Telegram audio ingestion

Voice notes, audio uploads and audio documents use the existing authorized private-chat
poller. Authorized audio is committed with the polling offset to `telegram_audio` before
any download. One background worker downloads with the service-owned Telegram adapter,
then runs bounded local FFmpeg decoding and the selected transcription backend.
The default is the official OpenAI audio transcription API, explicitly authorized by
the human for this feature. Local whisper.cpp remains an optional alternative.
Transcripts use the ordinary Butler `telegram` user inbox, with
`source=authorized_human_telegram` and `audio_transcription` provenance. They are never
promoted to system instructions. Recognition may be inaccurate; no substitute transcript
is generated on failure. Captions, original sender/date/chat/message/update/reply IDs,
question correlation and open-question context accompany the transcript.

## Activation prerequisites

Provision FFmpeg on the service host and expose it on the Wingman service's PATH.
For the default backend, provision the existing authorized OpenAI credential as
`OPENAI_API_KEY` in the **Wingman service process environment**, using the service
manager's secure environment facility (or the existing ignored service configuration).
An export in an interactive operator shell is insufficient for an independently managed
service. Never place credentials in source, settings proposals, tickets or diagnostic
output. Do not print the environment or key. Only confirm presence without its value.
The separately assigned coordinator CorporateFixer handles the authorized credential
source; the maintenance sandbox does not inspect it.

Nonsecret runtime contract:

- `WINGMAN_AUDIO_BACKEND=openai` (default).
- `WINGMAN_OPENAI_TRANSCRIPTION_MODEL=whisper-1` (default); a model supporting
  `POST https://api.openai.com/v1/audio/transcriptions` with JSON response may be selected.
- `OPENAI_API_KEY` must be nonempty, valid and authorized for that model and API usage.
- Outbound TLS access to `https://api.openai.com` must be allowed on the service host.
  This adapter deliberately ignores proxy environment settings and never follows redirects.
- No OpenAI SDK, local speech model, or whisper executable is required for OpenAI mode.

To opt into local operation, set `WINGMAN_AUDIO_BACKEND=local`,
`WINGMAN_WHISPER_BIN` (default `whisper-cli`) and `WINGMAN_WHISPER_MODEL` to an
operator-provisioned multilingual model. Keep installed tools/models inside the assigned
account's real `~/workspace` tree. No engine or model is downloaded by Wingman.
Local model choice must fit memory and the 180 second recognition timeout.
Both backends detect language automatically. Unknown backend selections, missing key,
or missing local prerequisites fail audio explicitly while text/startup continue working.
There is no automatic fallback that silently changes where human audio is sent.

Use sealed maintenance review, normal publication and the existing restart workflow.
After provisioning and activation, the operator must first run a service-owned synthetic
**spoken** audio request with a known phrase through the configured adapter, outside
Telegram. Record only success, model and recognition outcome, never the key or raw
provider errors. This checks actual credential access, TLS, billing and model availability;
silence fixtures and mock responses do not establish recognition. Then the human should
send a short known spoken phrase as a voice note and
as an audio upload, plus a reply to an outstanding question. Observe the received,
transcribing and transcribed notices, one Butler user inbox job per update, accurate
transcript, original reply/question metadata and healthy ongoing text polling. Record
actual activation and acceptance evidence before calling this deployed. Do not start a
second Telegram poller or direct product agents from development.

## Limits and recovery

The queue accepts at most 16 outstanding recordings; excess uploads receive a busy
response. Maximum download is 20 MiB, checked in metadata and while streaming. Maximum
speech length is 300 seconds, checked again after decoding (the decoder stops at 301
seconds). Supported containers are Ogg/Opus, MP3, M4A/MP4, WAV, FLAC, AAC and WebM.
FFmpeg verifies content independently of Telegram MIME/extension hints. Playlist
formats and network decoding protocols are excluded.

Downloads time out after 60 seconds; decoding after 30 seconds; recognition after 180
seconds (OpenAI also has a 10 second connection/pool timeout). The decoded upload is
mono 16 kHz WAV, at most 300 seconds, below the 20 MiB input limit. Provider response
streaming is capped at 128 KiB and transcript text at 64 KiB. OpenAI receives only the
normalized audio and model setting, without Telegram identity/caption metadata.
Temporary download/recognition failures, HTTP 429 and HTTP 5xx get up to three total
queue attempts, with 10/20 second delays; there are no nested HTTP retries. Timeouts
may repeat a billable provider call if its outcome is unknown. HTTP 401/403 fail with a
safe authorization notice without retry. Other HTTP failures and malformed responses
fail without reflecting provider bodies. Invalid format, size, duration, empty speech
output and missing backend
fail explicitly. Received, transcribing, retry, success and failure acknowledgments use
the existing durable outbox and its uncertain-delivery policy. Notices identify the
original message ID. A failure never queues fabricated text to Butler.

The original inbox metadata and attachment IDs persist in SQLite using existing tracker
retention. Raw audio is never stored in the database or logged. Downloads, decoded audio
and transcript output live in a 0700 private per-attempt directory under
`ProjectTracker/telegram-audio`; download files use 0600. All temporary files are removed
on success, failure or cancellation. Startup removes orphan attempt directories and
requeues interrupted work. Persisting the transcript job, completion state and success
notice is atomic, with the existing `telegram:<update_id>` inbox dedupe key. A restart
can repeat computation, but cannot duplicate the Butler job. Operator changes cancel
old queued audio before download/delivery. The health endpoint reports
`telegram_audio_error` if storage/filesystem failures interrupt the worker; it retries
recovery every five seconds. Engine output and credential-bearing
transport exception strings and provider error bodies are never logged. Transcript
provenance identifies the actual selected backend (`openai` or `local_whisper_cpp`).
