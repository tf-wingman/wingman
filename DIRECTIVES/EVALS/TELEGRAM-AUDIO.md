# Telegram audio maintenance evidence

## OpenAI backend follow-up (M-53036ebb34d2)

The human explicitly authorized use of the existing OpenAI credential and audio API.
OpenAI is now the default backend; local whisper.cpp is optional. The prior local-model
activation dependency below is superseded for OpenAI mode. See
`DIRECTIVES/RUNBOOKS/TELEGRAM-AUDIO.md` for the service-owned credential contract and
required activation/acceptance steps.

Focused command in the isolated `a01-change` worktree:

```sh
/home/adjutant/workspace/wingman-fleet/toolchain/.venv/bin/python -m pytest -q --basetemp=../scratch/openai-final-tests tests/test_telegram_audio.py tests/test_coordination.py -k 'audio or telegram or ingress or openai'
```

Result: **46 passed, 13 deselected in 10.37 seconds**, one existing Starlette/httpx
warning. The app-lifespan test exercises real audio worker startup/cancellation and
health without a Telegram poller. No full suite or production execution was run.

Additional checks use real FFmpeg with synthetic WAV input and an HTTP MockTransport:
voice/audio/document ingress reaches the OpenAI adapter with multipart normalized WAV,
model and JSON response settings; safe error mapping for 401/403/429/500/400/redirect,
network failures/timeouts, malformed/empty/oversized responses; three total transient
attempts and no permanent-error retries; actual backend provenance, dedupe and private
file cleanup. Cancellation while HTTP is blocked preserves text responsiveness, closes
the attempt and leaves durable work recoverable. Missing credentials and unknown backend
selection fail audio safely; local selection remains available. Config repr excludes
the OpenAI key and publication audit rejects its accidental inclusion. Test credentials
are explicit inert markers; no real credentials were read or used.

**Not verified here:** real OpenAI authentication, billing, model access, recognition,
service environment provisioning, deployment/restart, or native Telegram/Butler acceptance.
Network is disabled and credential provisioning is assigned separately to the
coordinator CorporateFixer. The maintenance room carries the exact deployment contract
and request for operator evidence. A successful mock or silence decode is not live
speech recognition evidence. Normal Hunter review/publication/activation must precede
service-owned spoken-audio API and Butler inbox acceptance checks.

## Original local-only revision evidence

Task: M-1c3d7a5cf507. Disposable authorized Endeavour maintenance checkout;
no production changes, Telegram polling, service restarts or speech model downloads.

Focused reproduction from the feature checkout with the supplied trusted interpreter:

```sh
/home/adjutant/workspace/wingman-fleet/toolchain/.venv/bin/python -m pytest -q --basetemp=../scratch/audio-tests tests/test_telegram_audio.py tests/test_coordination.py -k 'audio or telegram or ingress'
```

Result: 27 passed, 13 deselected in 5.88 seconds. One existing FastAPI/Starlette
httpx deprecation warning. An additional synchronous TestClient tracker check hung
and was interrupted; the focused async app-lifespan/health check passed, including
the real audio worker startup and cancellation, without opening a network poller.

The focused tests exercise authorized voice/audio/document ingress, adapter getFile and
stream download, explicit user-inbox provenance and original reply/question metadata;
unauthorized rejection before download; update dedupe; bounded retries; SQLite reopen
and interrupted-worker recovery; atomic inbox rollback; queue capacity; unsupported,
oversize, duration, download, recognition, empty transcript and missing backend errors;
private temporary cleanup; transport-error redaction; and text input while recognition
is blocked. Telegram HTTP and recognition are doubles, never production traffic.

`test_real_ffmpeg_and_cli_contract_with_synthetic_audio` additionally encodes a tiny
synthetic silence fixture to Ogg Opus for voice, and uses PCM WAV for audio upload.
It exercises real local FFmpeg decoding, the whisper.cpp command-line contract with
an explicit stub executable, then durable Butler delivery. The stub text is labeled
STUB. This proves pipeline plumbing, not speech recognition or live audio acceptance.

Material blocker: FFmpeg is installed in the maintenance environment, but neither
`whisper-cli` nor `whisper` executables nor whisper/faster_whisper/vosk Python backends
were available. No authorized local speech model was supplied. Network is disabled;
no credentials were inspected. An actual spoken-audio transcription demonstration
cannot be claimed. The operator must provision/identify an authorized local engine and
model, then follow RUNBOOKS/TELEGRAM-AUDIO.md after reviewed publication/restart.
