# User objective — November 5, 2026

Source: supplied goal-objective.md attachment. This record deliberately excludes its bot credential.

This is the original build record. The current agent workspace and access rules
in [FLEET.md](FLEET.md) supersede the original product work directory.

## Boundaries

- Build from scratch using the prototype and research as references. The replacement
  implementation now lives in the `main/` checkout.
- Generated products and shared coordination live in ~/neuralForge/wingman.
- Use /tmp/wingman for temporary files where possible. Both the coordinator and remote
  worker have Codex; their machine-specific configuration is local.
- Store the bot credential and allowed Telegram username in ignored, mode-0600 `.secret`.
- Use the authorized account in the already signed-in Telegram app for live testing.

## Required organization

1. Butler is a real Codex agent listening to Telegram. Butler communicates with the human.
2. ProjectMaster is a real Codex agent: classify new/existing requests against the shared
   project registry, preserve context, notify Butler when a new project is created.
3. ProductMaster is a real Codex agent per project: choose discovery depth, research
   product/market/technology where appropriate, persist assessments and questions,
   iterate on actual human replies, then write scope/specifications, test scenarios and product DoD.
   A mockup should get proportionate discovery. A substantial LOS needs deep discovery.
4. TechMaster is a real Codex agent per project: clarify directly with ProductMaster,
   split agreed scope into actionable tickets, dependencies, file ownership and acceptance checks.
5. BackendCoder, FrontendCoder, MobileCoder, TestMaster are real independently spawnable
   Codex instances. Workers update tickets and Room2; TestMaster owns functional/manual/automation
   checks. Security and DevOps are outside TestMaster's scope.
6. ProjectTracker is a single shared durable registry with ticket status, assignee, comments,
   attempts and a lightweight web UI. All agents use it for coordination.
7. Each project directory has DIRECTIVES/ including SCOPES, SPECS, HARNESS and other
   relevant sections inspired by DesignCat's durable/transitional document distinction.
8. Communication/Room1 contains Butler, ProjectMaster, ProductMaster, TechMaster.
   Room2 contains ProductMaster, TechMaster and workers. Escalate Room2 → Room1 → human.
9. ProjectMaster periodically wakes, checks progress/blockers and follows up; it sleeps
   between checks. Repeated idle polling should not spend model tokens without useful work.

## Required sequence and acceptance

- [x] Read objective, prototype, research and DesignCat DIRECTIVES organization.
- [x] Persist detailed requirements and implementation notes before coding.
- [x] Implement durable coordination, real Codex agents, Telegram, tracker and rooms.
- [x] Verify runtime behavior, restart safety, questions, ownership and parallel projects.
- [x] Start Wingman and declare the human-only control boundary.
- [x] Through the authorized Telegram account, request two products in parallel:
  - mortgage LOS for new houses, conventional and Islamic lending;
  - analytics product similar to Redash.
- [x] Answer Wingman's discovery questions through Telegram with a coherent bounded pilot scope.
- [x] Observe actual product implementation/testing and record evidence and limitations.

Once operational, the Wingman development agent must NOT directly steer any Wingman agent,
impersonate Butler, edit generated product implementation, or bypass Telegram to guide the products.
Read-only inspection and Wingman infrastructure repairs remain allowed. Test results must
distinguish infrastructure fixtures, real Codex execution, Telegram exercise and product acceptance.
