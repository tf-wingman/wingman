# Wingman directives

SPECS is the source of truth for product scope, architecture, workflows,
and accepted decisions. Keep open questions, audits, and review notes in REVIEWS.
Write specs in terms of required behavior and
module responsibilities. Leave implementation choices to the agent
building the feature. The plans describe backend packages, proposed API contracts,
client workflows, delivery order and acceptance checks.

For each Wingman glossary term, name what kind of thing it is and what
distinguishes it. Use one or two short sentences.
Put examples, behavior, and rationale in the specification that owns them.

- The [specification index](SPECS/INDEX.md) lists the product and module contracts.
- The [webapp scope](FE_SPECS/INDEX.md) defines the Commander experience for each service.
- The [terminal client scope](CLI_SPECS/INDEX.md) covers remote connections, interaction and service workflows.
- The [backend requirements](NOTES/BE_4_FE.md) map those workflows to proposed API and database changes.
- The [implementation plans](PLANS/INDEX.md) cover the three backend services, their webapps and their terminal clients.
