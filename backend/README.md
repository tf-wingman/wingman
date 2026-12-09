# Wingman backend

Use Python 3.14 or later and PostgreSQL 18 or later. The services own separate schemas in one database. Separate runtime roles
limit each service to its own schema and named cross-service projections. The migration command
runs under a deployment role able to create schemas and grant access.

```sh
uv sync --all-packages
export WINGMAN_DATABASE_URL='postgresql://deployment-role@localhost/wingman'
uv run wingman-db migrate
```

For a new database, `wingman-db install` installs the canonical schema directly.
`migrate` applies frozen revisions and checks their recorded checksums.
Both commands acquire the same database migration lock.

The [local setup](../README.md) creates editable TOMLs in the ignored
`config/local/` directory from the templates in `config/examples/`. You can
also point `--config` at an operator-managed file elsewhere. Each node has its
own config file and node UUID. The cluster UUID is shared.

```sh
export FORMATION_DATABASE_URL='postgresql://formation-role@localhost/wingman'
uv run wingman-formation-server --config /path/to/formation.toml
uv run wingman-hangar-server --config /path/to/hangar.toml
uv run wingman-file-store-server --config /path/to/file-store.toml
```

Set `tls.certificate` and `tls.private_key` for direct HTTPS, or terminate TLS at
a deployment proxy. `path_prefix` mounts the whole service, including health
checks, beneath that prefix. The API then lives at `<path_prefix>/api/v1`.
OpenAPI and Swagger are at its `/openapi.json` and `/docs` paths.
Liveness and readiness use `<path_prefix>/health/live` and `/health/ready`.

For an HTTP deployment, omit the TLS certificate/key and explicitly pass
`--allow-insecure-http` to each server command. The flag also permits HTTP
connections to the other services and `ws://` delivery from Formation. It is
a startup flag, not a TOML setting. HTTPS connections still verify certificates.
Without the flag, the server entry points require a TLS certificate/key and
service clients accept only HTTPS endpoints. A proxy with an HTTP upstream
also requires this flag on that upstream service.

## Service roles

Each runtime role needs USAGE on its schema and DML on its owned tables.
Create the roles through your PostgreSQL deployment tooling, then apply grants
using the deployment connection in `WINGMAN_DATABASE_URL`:

```sh
uv run wingman-db grant --schema hangar --role hangar_runtime
uv run wingman-db grant --schema formation --role formation_runtime
uv run wingman-db grant --schema file_store --role file_store_runtime
```

Repeat these commands after each migration, before starting the upgraded services.
They are idempotent and grant cross-service SELECT only on named projections.
Default privileges cover future tables in the role's own schema; newly introduced
cross-service views require reapplying these grants. The commands grant privileges
to existing roles and do not create roles or configure their credentials.

For chat, first create the local Wingman or Coordinator instance through the
instance API. Add its returned UUID and its own bot accounts to that node's
operator TOML, then restart Hangar. Each node needs the same Commander handle
mapping and its own agent account bindings. Use usernames without an `@` prefix;
`external_account_id` is the bot's platform user ID.

```toml
file_store_url = "https://files.example/api/v1"

[commander_handles]
telegram = "your_telegram_username"
discord = "your_discord_username"

[[chat_accounts]]
instance_id = "019b2a9e-c600-7000-8000-000000000001"
platform = "telegram"
external_account_id = "123456789"
token_env = "HANGAR_TELEGRAM_BOT_TOKEN"

[[chat_accounts]]
instance_id = "019b2a9e-c600-7000-8000-000000000001"
platform = "discord"
external_account_id = "987654321"
token_env = "HANGAR_DISCORD_BOT_TOKEN"
```

Supply the referenced credentials in Hangar's environment. They stay out of
coding-tool processes. Hangar verifies the bot's identity before listening.
The configured Commander can send a DM or explicitly mention the bot in a Telegram
group or Discord server channel. Use the Telegram bot's @username or select the
Discord bot in the mention picker. Each bot must be a member and able to send
messages and files in the target channel or thread. Discord attachment retrieval
requires Read Message History. Discord uses standard guild and guild-message
intents. For Telegram, test a plain mention in the group. If privacy mode filters
it out, disable Group Privacy for that bot in BotFather and re-add it to the group.
Attached files must reach File Store before the message is sent to the agent.
Replies use the source chat, including its thread or topic. Unsolicited output selects the latest inbound DM
when sending begins. Unknown send outcomes remain visible in the transcript
and are not automatically sent again.

Inspect original inputs through `GET /chat/inbox`, including stalled attachments
that do not yet have a Conversation entry. `GET /chat/accounts` exposes observed
connection state, and `GET /chat/outbox` exposes delivery intent and individual
part receipts. These routes use the configured API prefix and snapshot pagination.
Agents can emit text or stored files through `POST /chat/outbox` with an
`Idempotency-Key`, their own actor and instance IDs, text, and attachment references.
Supply `source_message_id` for a direct reply; omit it for a follow-up routed at
send time. The generated OpenAPI describes the exact request and response.

OpenCode remains the default coding tool. To use Codex, clone a compatible
harness, select Codex and its model and effort, then spawn using the profile ID.
To inspect an installed Codex app-server, call `POST /coding-tools/codex/probes`
on its Hangar node with an actor and `Idempotency-Key`. The probe records the
node's model and effort catalog without creating an agent or running a model.
For Claude Code profiles, install the Claude Agent SDK adapter on the Hangar
node's PATH with `npm install -g @agentclientprotocol/claude-agent-acp@0.90.0`
and authenticate it on that node. Hangar checks the adapter's advertised model
and effort when starting work. The adapter persists a new thread on its first
prompt. A restart before the first prompt can leave the thread unavailable.
Hangar retains the native thread ID across restarts and supplies the saved
model and effort on each turn. Coding-tool threads remain separate even when
different tools happen to return the same reference.

The harness editor gets its choices from `GET /coding-tools`, backed by the
packaged `agent_registry/model_catalog.json`. Profiles can be saved before the
tool or model is available. Hangar checks availability when creating an instance.
Profile edits apply to future instances.

From `backend/`, run `uv run python scripts/refresh_model_catalog.py` to refresh
the JSON in the checkout. It reads OpenCode's public Models and Go catalogs and
the local OpenCode and Codex model choices without running a model turn.
Review the Claude Code and Antigravity entries against their documentation:

- https://opencode.ai/docs/console/api/models/
- https://code.claude.com/docs/en/model-config
- https://antigravity.google/docs/models/
- https://antigravity.google/docs/cli/headless/

Run integration checks against a disposable PostgreSQL server with a test
administration role allowed to create databases and roles. Each test creates
and drops its own uniquely named database.

```sh
WINGMAN_TEST_DATABASE_URL='postgresql://test-admin@localhost/postgres' uv run pytest
uv run ruff check .
uv run ruff format --check .
uv build --all-packages
```

On a test node with authenticated Codex and OpenCode, run the Coding release
provider check against the disposable database configured in
`WINGMAN_TEST_DATABASE_URL`.

```sh
WINGMAN_TEST_OPENCODE=1 WINGMAN_TEST_LLM=1 WINGMAN_TEST_CODEX=1 uv run pytest \
  services/formation/tests/test_direct_task_native.py -k 'normal and (codex or opencode)'
```

The installed Claude adapter has an optional live integration check. It
exercises a Formation Task, its approval and a direct Coding turn on an
authenticated test node.

```sh
WINGMAN_TEST_OPENCODE=1 WINGMAN_TEST_LLM=1 WINGMAN_TEST_CLAUDE=1 uv run pytest \
  'services/formation/tests/test_direct_task_native.py::test_real_direct_task_and_acceptance_disconnect[normal-claude_code]'
```

The fixture uses OpenCode for the idle administrator and manager bindings.
It answers only the Claude approval for writing its own temporary receipt file.
