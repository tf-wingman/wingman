# Wingman Newman

This is the new implementation. The prototype and research are read-only references.

- SCOPES/OBJECTIVE.md: durable user requirements and completion checklist.
- SCOPES/FLEET.md: account, workspace, and CorporateFixer access boundaries.
- SPECS/ARCHITECTURE.md: runtime, persistence, role and failure contracts.
- SPECS/BUTLER-ROUTING.md: intent-based routing between the team and CorporateFixer.
- PLANS/IMPLEMENTATION.md: ordered implementation and validation.
- PLANS/TWO-HOSTS.md: Remote-first execution, preserving the Mac coordinator and existing projects.
- RUNBOOKS/CLAUDE-CODE.md: opt-in documentation-based Claude Code adapter, activation and limitations.
- RUNBOOKS/OPERATIONS.md: installation, operation, recovery and tests (created during implementation).
- EVALS/: measured validation and experiment record; never treat plans as results.
- EVALS/FLEET.md: fleet availability, failover, Telegram, and private routing verification.
- EVALS/MAINTENANCE.md: isolated review, Git publication, and deployment verification.

Product projects use the same separation: SCOPES for agreed boundaries, SPECS for behavior,
RESEARCH for sourced discovery, PLANS for work, RUNBOOKS/HARNESS for execution,
EVALS for evidence, and NOTES for transient observations.

Wingman changes follow [the maintenance protocol](SPECS/MAINTENANCE.md).
See [the maintenance runbook](RUNBOOKS/MAINTENANCE.md) for deployment and recovery.
