# Implementation plan

Status: completed November 5, 2026. See EVALS/INFRASTRUCTURE.md and
EVALS/TELEGRAM-EXPERIMENT.md for actual outcomes, live recovery proof and limitations.

1. Preserve requirement record and source boundaries. Store credential safely. Create uv project.
2. Implement SQLite store with durable project/agent/job/ticket/question/message/outbox records,
   transactions, ownership, dependency checks, optimistic document versions and file projections.
3. Implement Codex JSONL client, dynamic tool dispatcher, role instructions and bounded scheduler.
   Generate installed schemas; run real protocol smoke test before Telegram rollout.
4. Implement authenticated Telegram long polling and durable outbox. Only the configured account's private
   messages are accepted. Do not consume updates in a separate testing poller.
5. Implement local tracker, ticket detail, comments, rooms, documents, agent health and questions.
6. Test classification flow with provider doubles; cover actual persistence failure boundaries,
   replay, stale ownership, cross-project access, restart recovery and Telegram chunking/routing.
   Verify local UI in a browser and real Codex tools independently.
7. Run persistent owned Wingman service. State the transition to Telegram-only product direction.
8. Through the native Telegram account, request both products without prewriting their specifications.
   Answer actual discovery questions with bounded functional-pilot decisions. Observe tracker/rooms
   without steering agents. Fix Wingman infrastructure if needed and record repairs.
9. Validate actual delivered product URLs and evidence; keep the goal open while required work remains.

## Implementation decisions

- Local-first web app; Sites cloud publication is unsuitable for the local-process coordinator.
- SQLite plus generated Markdown gives transactions and easy inspection without Postgres setup.
- Use uv-managed Python with direnv activation; no global dependency changes.
- Initial implementation ran on the Mac. Superseded by PLANS/TWO-HOSTS.md: new project teams
  execute on the remote worker; the Mac retains coordination and existing delivered projects.
- Allocate Wingman port 4520, separate from the original prototype.
- Runtime prompts and tool capabilities are established before activation. After activation,
  product choices go exclusively through Telegram; no direct developer-agent work injection.
