# Maintenance workflow verification

- The full suite passed on the coordinator and the maintenance worker.
  It covers exact-revision approval, rejected and stale reviews, advanced upstream
  protection, private settings, workspace collection, role isolation, and
  CorporateFixer controls scoped to an exact running turn.
- A live sandbox probe on the worker confirmed that its task copy was writable,
  an outside sentinel was not readable, and the probe could not connect to the
  coordinator over the network. An attempted write outside the granted copy did
  not appear on the host. Only disposable paths were used.
- In an isolated run with actual Codex sessions, Butler interpreted a naturally
  phrased request to change Wingman and dispatched Seeker. Seeker added seven
  regression cases and submitted the revised source. Hunter reviewed a separate
  sealed copy, ran the suite, demonstrated four expected failures against the
  old code, and checked 20,017 numeric cases plus six invalid inputs.
- The coordinator automatically published the approved revision to the isolated
  Git remote's main branch. Its parent was the original baseline, the published
  code matched the approved proposal, and the coordinator checkout did not move.
  No ordinary project room messages or tickets were created.
- A repeat run with the recorded-command gate enabled captured successful checks
  from Hunter's own review turn, published the sealed source, and completed Butler's
  private publication notification. Tests also cover automatic handoff of an edited
  draft and distinguishing Git success from a later local-settings conflict.
- A separate live agent test exercised CorporateFixer's operational route. It
  cancelled the one authorized queued team job, left a different job untouched,
  and delivered its report privately through Butler.
- The live service was restarted while idle after taking a verified database
  backup. The fleet and Telegram came back online, existing agent threads were
  retained, and the local tracker API exposed the separate Maintenance board.

The smoke ran without sending real Telegram messages or writing to GitHub.
Local deployment evidence and database backups are ignored by Git.
