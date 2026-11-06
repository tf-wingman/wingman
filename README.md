# Wingman

A local organization of real Codex agents, controlled through a configured Telegram bot.
This checkout is the replacement implementation. Research lives outside it.

The Mac stores canonical shared state in `~/neuralForge/wingman/ProjectTracker/wingman.sqlite3`.
New project teams execute on the remote worker over strict SSH, with source beneath its
`~/neuralForge/wingman/{slug}`. Canonical directives and room history mirror there from the Mac.
Existing delivered projects retain their Mac workspaces and Codex threads.

## Run

```sh
uv sync --locked
uv run python -m wingman
```

Tracker: http://127.0.0.1:4520

Requires uv-managed Python 3.15.2+, signed-in Codex CLI, and an ignored `.secret` for Telegram:

```ini
TELEGRAM_BOT_TOKEN=<bot credential>
```

`.secret` must remain mode 0600. No credential is returned to agents or exposed through HTTP.
Telegram accepts private messages from the sole operator fixed in `wingman/config.py`.
The first accepted message binds its numeric ID; later messages must match both that ID and
the username. Butler sends one concise fallback update when an incoming message goes ten
minutes without a successfully delivered response.

For SSH execution, copy `hosts.example.json` to `hosts.local.json` and fill in the
actual host IDs, accounts, workspace paths, SSH targets, and optional alternate addresses.
Without that file the coordinator runs locally under its own `~/workspace` tree.
Keep machine details, credentials, private notes, and logs in ignored files. Use
`.local/` or a `*.local.*` filename for other installation-specific files.

## Parallel feature development

From the permanent `main/` checkout, run `scripts/workspace/workspace_manager.py list`
and `scripts/workspace/workspace_manager.py create tracker-search`. The manager
assigns a sibling directory such as `a01-tracker-search/` and a branch such as
`agent/a01/tracker-search`, starting from committed local `main`. It leaves
uncommitted changes and ignored files in `main/`.

Work and test in the feature directory. Use the canonical manager under `main/`
to `sync <workspace>` when you want to merge local `main` into the feature, or
`close <workspace>` after the feature is clean and merged into local `main`.
Run `--help` for commands. Use Git for review and integration.

## Organization

Butler receives human messages and relays questions/deliveries. ProjectMaster tracks new/existing
projects. Each project has ProductMaster and TechMaster. Specialists are BackendCoder,
FrontendCoder, MobileCoder and TestMaster, with independent additional instances as needed.
Agents have durable inbox jobs, persistent Codex threads, identity-bound tools and named rooms.
The scheduler applies a global turn limit and per-host capacities, with one coordinator slot
reserved for Butler under background load. Each agent runs one turn at a time.
Butler and ProjectMaster stay on the Mac. An offline execution host holds its assigned work
in the queue; it does not push heavy work back onto the Mac. Lost SSH hosts reconnect automatically,
with retries starting at five seconds and backing off to one minute until available again.
Heartbeats verify that each Codex process responds and is signed in.

For live operational work, Butler dispatches CorporateFixer on the relevant host.
It can inspect projects and channel history, intervene in authorized team jobs,
and return results privately to Butler.

For Wingman code or configuration changes, Butler dispatches Seeker. Hunter tests
and reviews the sealed proposal. The coordinator automatically pushes the exact
approved revision to `main`; neither agent has push access. See the separate
Maintenance board and room in the tracker and the [maintenance runbook](DIRECTIVES/RUNBOOKS/MAINTENANCE.md).
All roles follow [the fleet access rules](DIRECTIVES/SCOPES/FLEET.md).

Product discovery and human answers precede technical tickets. Workers report review evidence;
TechMaster accepts tickets; ProductMaster checks product acceptance before declaring completion.
ProjectMaster wakes periodically only for actionable stalled work or errors.

## Verification and operations

```sh
uv run pytest -q
PYTHONPATH=. uv run python scripts/smoke_codex.py
PYTHONPATH=. uv run python scripts/smoke_codex.py --host linux-worker
uv run python scripts/service.py start
uv run python scripts/service.py status
uv run python scripts/service.py stop
```

The live smoke test creates an unrelated ephemeral transport-test thread, calls one dynamic
tool, and verifies turn completion. Passing a configured SSH host ID also verifies remote Linux execution
and directive mirroring. It does not create a Wingman product or message the bot.
Do not run product-direction experiments outside Telegram once Wingman is operational.

See DIRECTIVES/INDEX.md, DIRECTIVES/RUNBOOKS/OPERATIONS.md, and DIRECTIVES/EVALS/ for the
contract, recovery semantics and actual validation evidence. No cloud deployment is required.
