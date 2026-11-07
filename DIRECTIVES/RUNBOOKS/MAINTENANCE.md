# Operating the maintenance workflow

Keep the coordinator's checkout on the configured Git repository with write access
to `origin/main`. Wingman fetches the remote baseline for each request. Publishing
uses a temporary Git index. The restart helper fast-forwards clean local main
to the approved commit after its environment check and drain.
Branch protection and host authentication remain in force.
Publish the initial maintenance implementation to main before accepting source changes;
the coordinator refuses to base a maintenance task on a pre-maintenance tree.

Run `PYTHONPATH=. uv run python scripts/smoke_maintenance.py` for an end-to-end
check using real agent turns, captured Telegram delivery, and a disposable Git
remote. It does not use the production tracker, chat, or upstream repository.

Choose a maintenance worker with `WINGMAN_MAINTENANCE_HOST`; the preferred project
host is the default. Install the current standalone `wingman/remote_launcher.py`
on that worker using the configured launcher path. Keep the worker work root under
the authorized account's real `~/workspace`.

Provision a test interpreter and dependencies from a trusted lockfile outside the
disposable source copies. Use `WINGMAN_MAINTENANCE_PYTHON` for the absolute interpreter
path and `WINGMAN_MAINTENANCE_READ_ROOTS` for a JSON array of its read-only toolchain
roots. Put the toolchain under `~/workspace` and exclude credentials or user data
from those roots. Maintenance uses named [Codex permission profiles](https://learn.chatgpt.com/docs/permissions)
with no network, a writable task area, and no access to the publishing repository.
Hunter's candidate and baseline are read-only. Only scratch is writable in review.
Hunter uses the supplied `check-startup.py` with that interpreter. It starts an
isolated app lifespan, checks `/health`, and exits. Feature testing is outside this review.

Set `WINGMAN_RESTART_DIRECTORY` to the operator-owned `.workspace/restart/`
directory beside `main/`. A separate launchd job invokes the operator-owned
`.workspace/restart_wingman.py deploy-pending`. The helper checks the approved
SHA, clean main, installed dependencies, and live fleet heartbeats before
draining. New jobs remain queued during the drain. The helper records a healthy
deployment only after the new process, host heartbeats, Telegram polling, and a
fresh Butler reply are visible. `verify-live` runs the same checks without a
restart. If a prerequisite fails, the request stays pending for diagnosis.

Butler can read the board with `wm_status` and post to a task through the private
maintenance route. Humans can read the Maintenance screen in the local tracker.
A rejection queues the next Seeker revision with Hunter's feedback. Publication
retries transient failures. If upstream main moved, start a fresh authorized request
against the new baseline. Do not bypass the seal or force-push.

For local nonsecret tuning, Seeker may submit the reserved `.wingman-settings.json`
alongside the source. The task context lists supported keys and ranges; host capacity
and default host changes use existing fleet IDs. Hunter reviews that file as part of
the sealed revision. The coordinator never puts it in Git. After successful
publication it applies the values to `.local/reviewed-settings.json` if the local
baseline still matches. Settings-only work creates a Git review record without
publishing the values. Existing environment overrides take precedence. Changes
take effect on the next service start. Host addresses, credentials, trust pins,
and workspace boundaries remain operator-managed.

CorporateFixer's operational interventions are distinct from source maintenance.
It may send a targeted instruction, requeue a failed job, cancel queued work, or
request interruption of a specific active turn. It cannot target Butler, Seeker,
Hunter, or another CorporateFixer. The runtime checks the exact host and turn ID
before interrupting; acknowledgement and failures are reported privately to Butler.

Audio activation M-71a89842edac is bootstrapped by the source-reviewed
`wingman/audio-activation.json` reference. This avoids the old running publisher's
rejection of new proposal keys before it can publish the settings allowlist update.
It is part of the sealed source, normal publication and normal restart; no environment
injection or operator credential copying is required. Future reviewed settings may
select `openai_credential_reference: designcat_ai_openai` and
`audio_acceptance: M-71a89842edac`. These are symbolic references, never paths or keys.
The reference resolves only under the service account's own real workspace to
`engineering/adjutant/designcat/main/backend/conf/ai.conf`, selecting `api_key` in
`[ai.openai]` (INI/TOML assignment syntax, quoted or unquoted, no interpolation).
The service opens every workspace component without following symlinks and requires
a bounded regular file owned by its account. Missing/invalid files affect audio only.
The existing explicit `OPENAI_API_KEY` takes precedence. No maintenance agent reads
the credential; the coordinator service loads it only when transcription is requested.

After deployment, the service automatically performs **one attempt per reviewed
acceptance revision and authorization** using local macOS `say` speech, ffmpeg
decoding and the real OpenAI endpoint. The standing authorization also covers the
reviewed repair revision `M-88fcea073468-aiff-wav-v1`. The attempt marker is durable
before speech generation begins; unrelated restarts do not repeat it. It does
not use OpenAI speech synthesis or retry provider calls. Its synthetic Telegram input
is confined to a temporary acceptance store under the service root: no production
updates, poller, Telegram sends or agent turns. It reopens that database and checks
the actual transcript's Butler inbox job, provenance and deduplication. The normal
runtime consumes this same inbox kind as USER text. This checks durable ingress,
not an actual Butler response or native Telegram GUI delivery.

The fixture is normalized from `say`'s AIFF output to bounded mono PCM WAV before
entering Telegram ingestion. Production audio decoding keeps its existing container
allowlist, which excludes AIFF. The previous harness copied AIFF directly into the
upload and therefore deterministically failed decoding with `format` before upload.
That reproduction identifies a harness defect; the old opaque result alone cannot
prove which stages ran on the deployed service or whether its credential was valid.

`/health` field `audio_acceptance` and event `audio.acceptance` report status,
revision, stage, elapsed seconds, recognized synthetic text, and
inbox/provenance/dedupe results. Stages distinguish speech creation, fixture
conversion, isolated ingress, credential loading, audio decoding, provider upload,
provider response/parsing, and durable inbox verification. `provider_attempted`
means an HTTP attempt was initiated, not proof that the provider received it;
`provider_http_status`, when present, proves a response was received. Failures
expose fixed error codes, never exception text, credential contents or provider
bodies. A failed or interrupted attempt remains recorded and does not spend credit
again on restart; further attempts require a reviewed acceptance revision under
human authorization. Normal text startup and polling do not wait for this check.
The network-disabled maintenance sandbox cannot execute this live check; a live
result exists only after the reviewed revision has been published and restarted by
the service deployment workflow. Missing `say`, ffmpeg, credential or connectivity
will be reported there as a failed check, never as a successful live verification.
