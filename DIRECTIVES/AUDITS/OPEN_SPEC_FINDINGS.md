# Open Wingman specification findings

Original review against `main` at `e65165e`, before implementation. The original
findings below are retained. Their implementation dispositions as of 2026-12-07
are recorded here and reconciled in [final acceptance](FINAL_ACCEPTANCE.md).

| Original finding | Current disposition | Evidence / scope |
| --- | --- | --- |
| Starting a Project Manager turn (original finding #1) | Remains a proposal, unimplemented. | `BACKEND_DISPATCH.md` explicitly labels project requests and the first PM turn as proposed payloads. The goal requires keeping that distinction; this was not silently promoted into accepted behavior. Ordinary Project creation and Drone Task dispatch are implemented. |
| Task state after a connector error (original finding #3) | Error recording and delivery inspection implemented; automatic continuation policy remains unspecified. | Hangar preserves the original error, Formation records the execution/delivery condition, and uncertainty prevents blind replay. Permanent thread loss has its specified cancellation behavior. No automatic continuation rule was invented. Backend error/recovery checks passed in the full 466-test run. |
| Corrections submitted after scope freezes | Resolved in implementation. | Corrections remain historical appendages. Effective scope is reconstructed from accepted scope amendments and frozen at Submitted; later scope amendments are rejected. `test_frozen_scope.py` and annotation/history tests passed. |
| Routing a worker’s question and the Commander’s reply | Remains a proposal, unimplemented. | The separate relay proposal in `BACKEND_DISPATCH.md` is not an accepted automatic workflow. Questions, answers, explicit pause/resume and follower notices are supported. |
| Chat ordering when an attachment stalls or a platform repeats delivery | Required admission/redelivery behavior implemented; permanent-failure disposition remains a policy boundary. | Original DMs retain arrival order; admission waits for every attached file. Platform message IDs suppress redelivery without suppressing intentional identical messages. A stalled transfer and its retry condition remain visible and pending; no new discard/skip policy was invented. Chat ingress/transfer/service tests passed. |
| Tracing a memory to the original Commander message | Resolved in implementation. | Immutable original inbound records are separate from prepared Conversation input. Both the prepared prompt and derived memory retain their source link. Shared Memory, chat and native memory tests passed. |
| Revisions in the Project Library and Shared Library | Resolved in implementation. | Library membership/index revisions commit together; optimistic concurrency protects edits. Immutable hash references and retained document revisions resolve earlier citations after changes or retirement. Library API and real attachment-alias tests passed. |
| File Store upload hashes | Resolved in implementation. | SHA-256 over original bytes, 64 lowercase hexadecimal characters, is the public contract. Publication verifies digest/size; mismatch is 422 with staging cleanup. Disk/S3, real HTTP upload and client download tests passed. |
| Independent acceptance review | Resolved by the accepted role presets and explicit user instruction. | Assignee, Tester and Fixer may be the same Drone, and Tester/Fixer are optional together. The older workspace guidance does not introduce a distinct-reviewer requirement into this workflow. Independent implementation validation does not change Task role rules. |

## Partially resolved

### Starting a Project Manager turn (original finding #1)

The Project Manager can assign research and scoping to Drones through ordinary Tasks. The earlier step is still missing. When a Commander asks Wingman to plan work for a project, the Administrator is directed to contact its Project Manager through Formation. Which request does Formation deliver to that manager, and what starts the manager’s planning turn so it can create the first Task? [Administrator](../SPECS/HANGAR_AGENTS_HANGAR_ADMINISTRATOR.md) · [Project Manager](../SPECS/HANGAR_AGENTS_PROJECT_MANAGER.md) · [Task dispatch](../SPECS/FORMATION_TASK.md)

### Task state after a connector error (original finding #3)

Confirmed permanent loss of a required worker’s thread cancels the Task. A Tester can also encounter a connector error during an active turn and produce no result while its bound thread still exists. Hangar records and reports the error. What should Formation show for that Task, and what makes the same Tester eligible to continue? [Connector failures](../SPECS/HANGAR_AGENT_HARNESS.md#coding-agent-connector) · [Conversation history](../SPECS/HANGAR_CONVERSATION.md#conversation-and-task-history) · [Thread loss](../SPECS/FORMATION_TASK_LIFECYCLE.md#permanent-thread-loss)

### Corrections submitted after scope freezes

Every review and fix uses the requirements frozen at **Submitted**. The remaining question is how Formation handles a correction that purports to supersede an earlier requirement after that point. Does it reject the correction or accept it as a historical note? In either case the Tester continues to use the frozen definition of done. [Task history](../SPECS/FORMATION_TASK.md#task-history) · [Task scope](../SPECS/FORMATION_TASK.md#task-scope) · [Tester and Fixer handoffs](../SPECS/FORMATION_TASK.md#tester-and-fixer-handoffs)

## Open

### Routing a worker’s question and the Commander’s reply

Two Fixers on different Tasks can both pause for clarification. Which Commander-facing agent relays each question, how does a DM reply identify the outstanding question and Task, and who determines that the answer is sufficient to resume that Fixer? [Interruptions and outcomes](../SPECS/FORMATION_TASK_LIFECYCLE.md#interruptions-and-outcomes) · [Chat Adapter](../SPECS/HANGAR_CHAT_ADAPTER.md)

### Chat ordering when an attachment stalls or a platform repeats delivery

Hangar processes DMs in arrival order and holds a message until all its files are available. If the first message’s upload permanently fails, what happens to that message and to the text message waiting behind it? The adapter also needs a rule for recognizing a platform’s redelivery while preserving two identical messages the Commander deliberately sent. [Chat Adapter](../SPECS/HANGAR_CHAT_ADAPTER.md)

### Tracing a memory to the original Commander message

Shared Memory requires the Commander’s original wording. Conversation explicitly records the prepared input, which can contain additional harness instructions. Which durable record preserves the raw DM, and how do the prepared prompt and the derived memory each refer back to that same message? [Shared Memory](../SPECS/HANGAR_SHARED_MEMORY.md) · [Conversation](../SPECS/HANGAR_CONVERSATION.md) · [Chat Adapter](../SPECS/HANGAR_CHAT_ADAPTER.md)

### Revisions in the Project Library and Shared Library

The Library spec defines membership and indexes. When a Task cites a document, what identifies the exact revision? The design notes also leave open when additions, edits, and removals become visible, what happens to competing edits, and how an earlier citation resolves after removal. [Library](../SPECS/FORMATION_LIBRARY.md) · [Library workflow proposals](../REVIEWS/NOTES.md#scenarios-to-work-through)

### File Store upload hashes

Uploaders use a content hash to find existing bytes before uploading. Which algorithm and encoding must all clients use? When bytes are uploaded, how does File Store verify that they match the claimed hash, and what happens on a mismatch? The terminal client already specifies verification on download. [File Storage](../SPECS/FILE_STORE_STORAGE.md) · [File Store CLI](../CLI_SPECS/FILE_STORE.md)

### Independent acceptance review

The workspace-level `AGENTS.md` calls for independent acceptance review. Formation’s role presets explicitly allow the same Drone to implement, fix, test, and mark its Task **Done**. Which work requires a distinct reviewer, or does independent acceptance occur separately after **Done**? [Task role presets](../SPECS/FORMATION_TASK_LIFECYCLE.md#suggested-role-presets)
