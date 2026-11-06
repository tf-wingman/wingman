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
