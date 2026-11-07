# Telegram audio ingestion

Voice notes, audio uploads and audio documents use the existing authorized private-chat
poller. Authorized audio is committed with the polling offset to `telegram_audio` before
any download. One background worker downloads with the service-owned Telegram adapter,
then runs local FFmpeg and whisper.cpp. No new account, API credential or remote service
is used. Transcripts use the ordinary Butler `telegram` user inbox, with
`source=authorized_human_telegram` and `audio_transcription` provenance. They are never
promoted to system instructions. Recognition may be inaccurate; no substitute transcript
is generated on failure. Captions, original sender/date/chat/message/update/reply IDs,
question correlation and open-question context accompany the transcript.

## Activation prerequisites

The operator must provision FFmpeg and the whisper.cpp `whisper-cli` executable plus a
compatible multilingual model on the service host in the assigned account's real
`~/workspace` tree. Set `WINGMAN_WHISPER_BIN` to the executable (default `whisper-cli`)
and `WINGMAN_WHISPER_MODEL` to the local model. Language detection is automatic. No
model or executable is downloaded by Wingman. Model choice must fit the coordinator's
memory and the 180 second recognition timeout; the worker uses two CPU threads.
No dependency or production configuration was changed in this maintenance revision.
Without these prerequisites, uploads produce an explicit backend-unavailable response;
text input continues working.

Use sealed maintenance review, normal publication and the existing restart workflow.
After activation, the human should send a short known spoken phrase as a voice note and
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
seconds. Temporary download/recognition failures get up to three attempts, with 10/20
second delays. Invalid format, size, duration, empty speech output and missing backend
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
transport exception strings are never logged.
