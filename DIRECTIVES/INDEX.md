# Wingman node architecture

SPECS/DISTRIBUTED.md defines node membership, availability-first leader elections,
partition behavior, chat routing, and the external task-service boundary.

README.md covers installation and configuration. Live deployment evidence and
machine-specific settings belong in ignored local files.

SPECS/LAYOUT.md defines independent project/component ownership and explicit
configuration/storage decisions. RUNBOOKS/DEPLOYMENT.md owns this project's
build, package, supervisor and release workflow. contracts/README.md describes
the pinned Tasks consumer contract.

SPECS/AGENTS_AND_INTERFACES.md records runtime defaults, Lead/Worker ownership,
text adapter routing, temporary private allowlists and staged fleet rollout.

RUNBOOKS/USAGE.md contains detailed configuration and daily operation; the root
README introduces the product, user workflow and architecture.

AUDITS/2026-11-15-butler-delegation-and-reporting.md records the investigation
into missing investigation delegation, escalation and return-to-Butler reporting.
It contains findings and design options, not new runtime directives.
