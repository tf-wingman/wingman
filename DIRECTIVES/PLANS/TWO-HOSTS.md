# Two-host execution

Status: deployed and verified November 5, 2026. See EVALS/TWO-HOSTS.md for measured results.

User correction November 5, 2026: use both authorized machines and prefer the remote worker for compute-heavy work.
This supersedes the earlier Mac-only capacity decision. Do not direct existing product agents
or change generated product code as part of this infrastructure work.

1. Verify pinned SSH identity, resource capacity, installed Codex and authentication.
2. Keep the single Telegram poller, canonical SQLite tracker and Butler/ProjectMaster on Mac.
3. Add project-level host placement: new project teams execute on the remote worker by default;
   existing delivered projects retain Mac placement and their original thread IDs/processes.
4. Launch an owned remote Codex app-server over strict SSH JSONL. Keep credentials on each
   machine, do not copy Codex auth or the Telegram secret. Mirror canonical DIRECTIVES and room
   history over SSH; remote source/workspaces are authoritative on their execution host.
5. Apply host capacity limits without blocking Butler; if the remote worker is offline, hold remote
   work visibly rather than silently shifting heavy work back onto the Mac.
6. Show placement and readiness in the tracker. Validate routing, isolation, and missing-host
   handling with focused tests, then a real remote ephemeral Codex/tool/filesystem round trip.
7. Deploy only infrastructure while agents are idle; verify existing services and Telegram stay
   healthy. Do not create a product or inject instructions into existing Wingman agents for testing.
