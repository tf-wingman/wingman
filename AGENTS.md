# Developing Wingman

Wingman helps a human get software work done with an AI team across a fleet of
computers. It combines focused coding sessions with coordinated projects that
need planning, delegation, implementation and review. Shared task records make
ownership, progress and acceptance evidence visible through familiar chat interfaces.

## Product architecture

- Wingman coordinates project work on the configured Master, or elected leader
  when no Master is configured. Planning, research, repair and worker agents
  execute on their assigned hosts.
- Every node provides Lead and its persistent Worker coding threads for direct
  human work outside the task workflow. Keep these separate from Wingman,
  workers and unmanaged sessions.
- Wingman Tasks independently owns shared project/task state through HTTP
  contracts. Wingman owns conversations and local execution journals.
- Web chat, Telegram and Discord carry text. Context belongs to Wingman's
  database; replies return through the originating surface.

## Working rules

Read `README.md`, then the relevant specifications in `DIRECTIVES/SPECS/`:
`AGENTS_AND_INTERFACES.md`, `DISTRIBUTED.md` and `LAYOUT.md`.
Use standard distributed systems terminology.

Commit focused changes and push directly to main after appropriate checks.
Preserve unrelated edits and existing product processes. Keep credentials,
private deployment configuration and live data/evidence in ignored files;
use generic identifiers and loopback addresses in public examples.

Agent products belong in the configured workspace outside this checkout.
Wingman may also use `/srv/build/wingman` for anything it needs, including builds,
temporary files, reports and other working files. Use project- or work-specific
subdirectories there.
Never enter another account's files or bypass excluded paths and workspace
boundaries through links or mounts. Preserve Tasks authority, lease fencing
and independent review. Use uv, nvm and rustup for their respective toolchains.
