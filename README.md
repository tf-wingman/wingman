# Wingman

**An AI team that works across your computers.**

Wingman brings coding assistants, project coordination and everyday chat into
one system. Use it to build a feature, investigate a problem or delegate a larger
project. Work can move from a human request through planning,
implementation and review, with agents executing across a fleet you control.

## Two ways to work

- **Delegate a project to Wingman.** Give it a goal such as “build an issue tracker.”
  Wingman delegates delivery coordination to Project Manager. Product Manager defines
  requirements, Technical Manager defines methods, and Workers execute and independently review work. Wingman Tasks keeps
  the plan, ownership, progress and acceptance evidence visible throughout.
- **Work directly with Lead.** Each machine has an assistant for focused work
  sessions. Ask Lead for a new Worker thread or continue an existing one with its
  history intact. These sessions work directly with you outside the project board.

## Architecture

1. **Human interfaces:** web chat, Telegram direct chats and Discord DMs or server
   mentions carry requests to Wingman or a node's Lead. Wingman stores conversation
   context and replies through the same bot and channel that received the request.
2. **Coordination:** a configured Master hosts Wingman and schedules project work.
   Without a configured Master, leadership is elected. Every node retains its
   local Lead and executes its assigned agents through OpenCode or Codex.
3. **Shared project state:** the independent Wingman Tasks service owns projects,
   tasks, assignments, dependencies and acceptance evidence through an HTTP API.
   Each Wingman node stores its conversations and local execution history.

Work runs where its files, tools and compute live; source and artifact handoffs
are explicit. OpenCode is the default runtime; Codex can be chosen before a
session starts. That choice stays with the thread.

## Compose your team

Agent definitions, capabilities, coding runtimes and memory are independent
catalogs. Change names, roles, instructions, optional soul documents and the
lineup without editing the backend. An agent keeps its identity and learned
facts when a new conversation uses a different runtime.

Export the shipped definitions with `python -m wingman --export-library <directory>`
and set `library` in the node configuration to that directory. Edit `agents.json`,
`capabilities.json`, `runtimes.json` and `memory.json`, then restart the node.
The web UI lets Commander choose an agent's runtime, capability bundles and
memory collections. Agents can choose through `wm_configure` within their
configured grants. Selections apply to new conversations.

Capabilities combine Wingman tools, skill documents and HTTP MCP servers.
Runtime profiles choose an adapter, command, model, effort and credential
references. Learned facts and experiences live in a separate SQLite database,
scoped to an agent, project or organization, with source and author attribution.

## Start a node

Prepare uv, Node.js and the coding CLI you intend to use. Build the frontend and
create private node/network configuration from `config/examples/`, setting paths,
provider credentials, fleet membership and the Tasks endpoint for your deployment.

```sh
uv sync --project backend --locked
npm --prefix frontend ci
npm --prefix frontend run build
source backend/.venv/bin/activate
python -m wingman --config <node-config.json>
```

Open the configured URL and choose Lead for a direct session or Wingman for project
work. Start Wingman Tasks for the shared workboard. Telegram and Discord can
expose the same assistants through text chat. Keep private configuration untracked.

## Further reading

- `DIRECTIVES/RUNBOOKS/USAGE.md` — Configuration, messaging and daily operation.
- `DIRECTIVES/RUNBOOKS/DEPLOYMENT.md` — Builds, checks, services and releases.
- `DIRECTIVES/SPECS/` — Architecture, role contracts and source layout.
