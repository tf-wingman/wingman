# Adversarial review of the client specs and plans

Reviewed commit `536fa31` across the three webapps, three terminal clients, both shared shells, the CLI design research, and all seven files in PLANS. This was a document-level review. For each scenario, first trace what the specs require the Commander to see, then ask whether following the plans would detect an incorrect implementation. The status mapping and the numerical and filter examples below were also checked with small in-memory fixtures. Runtime behavior and performance remain unmeasured.

## Specification findings

### 1. An uncertain dispatch is invisible to the Commander — high

A Task is Created. Hangar records its input, attempts the send, loses confirmation and cannot establish whether the connector started. Formation must keep the Task Created, hold automatic retries and expose the uncertainty to the Commander. On both clients the card can look identical to an ordinary queued Task. Even opening its history need not explain the held dispatch. The proposed Task read includes status and history but does not request the delivery outcome. Counting all 13 Task statuses will miss this case.

Define where the Commander sees the affected dispatch and its outcome, and how a later confirmation updates it. Keep delivery state independent of Task status and the working-Task counter. [Dispatch retries](../SPECS/CODEBASE.md#dispatch-retries) · [Formation web](../FE_SPECS/FORMATION.md) · [Formation CLI](../CLI_SPECS/FORMATION.md) · [Requested reads](../NOTES/BE_4_FE.md#formation)

### 2. A valid endpoint can become a different deployment — high

A Config write to deployment A loses its acknowledgement. Before reconnect, the same base URL serves deployment B of the same service and major version. Both handshakes can succeed. B can have the same config revision and will have no record of A's idempotency key. Replaying the patch there can change B while A's outcome remains unknown. The CLI already requires reconciliation against the original target. Its endpoint-switch cleanup covers a URL change, while this case keeps the URL. The web spec checks kind and version. Neither describes what the Commander sees when the deployment ID changes underneath a draft or pending write.

Specify how drafts, cached data and unresolved commands stay bound to deployment identity and target scope across reconnection. The proposed metadata already carries the deployment ID. [Web connection and Config](../FE_SPECS/INDEX.md) · [CLI connection](../CLI_SPECS/INDEX.md#choosing-the-remote-service) · [Common API](../NOTES/BE_4_FE.md#common-contract-on-each-service)

### 3. Expiring a snapshot can change the meaning of a report click — medium

A Formation report counts two Testing Tasks at snapshot S. One moves to Done before the Commander opens that segment. The API proposal carries S and the filters to the board, but expired cursors restart on a fresh page. If S has expired, a one-card board can appear beneath a two-Task result without explaining the difference. The same ambiguity affects a partially paged board after refresh. Define the visible recovery when the old set can no longer be reproduced and when counts, cards and selection switch to the new snapshot. [Formation web reports](../FE_SPECS/FORMATION.md#reports-config-and-commander) · [Formation CLI](../CLI_SPECS/FORMATION.md) · [Snapshot and cursor rules](../NOTES/BE_4_FE.md)

### 4. A hash identifies the bytes but cannot carry the attachment name — medium

Two Task attachments use the same hash under different filenames. Open each link in a fresh browser tab and download it. File Store specifies the original attachment filename for this journey, yet the only published detail route identifies the hash. Both links can become identical if each app independently implements its part. Alias lookup cannot reconstruct which attachment was clicked. Agree how a producer conveys filename context to File Store through a shareable link, including escaping, reload, and hash-only fallback. The CLI catalog can still use its explicitly selected alias. [Formation attachments](../FE_SPECS/FORMATION.md#task-inspection) · [Hangar transcript](../FE_SPECS/HANGAR.md#transcript) · [File Store web](../FE_SPECS/FILE_STORE.md) · [File Store CLI](../CLI_SPECS/FILE_STORE.md)

### 5. Partially reported tokens admit different totals — medium

One completed turn reports 80 input and 20 output tokens. The next reports 30 input and omits output. One client can show 100 from one complete turn, another 130 known tokens from two turns. Both can claim to show “reported input plus output” with coverage. The backend proposal allows both counts to be nullable. Define the aggregation unit, coverage numerator and display of a partial day once for both clients. Entirely unknown and measured zero are already distinguished. [Hangar web metrics](../FE_SPECS/HANGAR.md#config-and-commander) · [Hangar CLI](../CLI_SPECS/HANGAR.md) · [Hangar data requirements](../NOTES/BE_4_FE.md#hangar)

### 6. Terminal paging bounds rows but leaves one large entry unbounded — medium

A Conversation has one very large prepared prompt. A reader can fetch a one-row page, wrap the entire prompt on the input thread, and evict all other pages. It satisfies the row limit yet can stall navigation. The terminal spec sets a latency target and asks for bounded caches. Neither its workload nor the proposed entries API defines a way to bound retrieval and rendering of an individual body while retaining access to its exact text. Define how the reader opens and traverses an oversized entry and how its memory bound will be observed. [Terminal responsiveness](../CLI_SPECS/INDEX.md#responsiveness-targets-for-acceptance) · [Hangar reader](../CLI_SPECS/HANGAR.md) · [Conversation reads](../NOTES/BE_4_FE.md#hangar)

### 7. Independent CLIs share one local profile file — medium

On first use, Hangar and File Store both load an empty profile. Each saves its tested URL under the same profile name. Two individually successful whole-file saves can leave only the second service configured. Temporary URL override precedence is clear. The shared settings contract leaves preservation of other services' entries during concurrent saves unspecified. Define the observable result for independent edits and for conflicting edits to the same setting. [CLI profiles](../CLI_SPECS/INDEX.md#choosing-the-remote-service)

## Cases the specs resolve

| Counterexample | Required result |
| --- | --- |
| Select file B while A's preview is loading, then A fails. | B keeps its own preview state. A late error for A is discarded. [Web](../FE_SPECS/FILE_STORE.md) · [CLI](../CLI_SPECS/INDEX.md#responsiveness-targets-for-acceptance) |
| A destination appears while a CLI download is streaming, or the received bytes fail their hash check. | Preserve existing bytes by default, publish only a verified transfer, and clean up the failed transfer. [File Store CLI](../CLI_SPECS/FILE_STORE.md) |
| A Hangar node is unreachable while its previously registered agents are idle. A custom definition still has a live binding. | Keep the last-known instances visible with observation time. Reject removal of the referenced definition. [Hangar web](../FE_SPECS/HANGAR.md) · [Hangar CLI](../CLI_SPECS/HANGAR.md) |
| One Task has Aria as Tester and Fixer on East, and Bo as Assignee on West. | An Aria-only filter counts it once. Aria + Assignee + East returns zero. Each of those values occurs on the Task, but no single assignment satisfies all three. [Board filters](../FE_SPECS/FORMATION.md#board) |
| Paused, Stopped by User and terminal Blocked occur in the same project. | The first two map to On hold and Blocked maps to Closed. Comparing the two lifecycle tables with the board gives exactly one lane for each of the 13 statuses. [Lifecycle](../SPECS/FORMATION_TASK_LIFECYCLE.md) · [Web lanes](../FE_SPECS/FORMATION.md#board) · [CLI board](../CLI_SPECS/FORMATION.md) |
| A row moves between mouse press and release, or the terminal shrinks with a draft open. | Reject activation of the displaced target and preserve draft and selection across resize. [Terminal controls](../CLI_SPECS/INDEX.md#screen-and-controls) · [Source review](../CLI_SPECS/RESEARCH.md) |

## Implementation plan findings

Each row describes how an implementation could pass the written checks and still misbehave, followed by a test that would distinguish the outcomes. Where a specification decision is open above, settle it in the owning spec before encoding its expected result in a plan.

| Plan | What can pass today | Discriminating check |
| --- | --- | --- |
| [Shared sequence and acceptance](../PLANS/INDEX.md) | A successful remote read and version check can pass even if a reconnect replays into a replacement deployment. Testing one binary at a time also misses lost profile settings. | Use two deployments of the same kind and major at the same URL in sequence. Lose A's write response and inspect B's write log as well as the client state. Start two different CLIs with one profile, save distinct service URLs concurrently, then reopen both. |
| [Hangar web](../PLANS/HANGAR_WEB.md) | Checking blockers before removal and separately retiring an eligible node misses work arriving between confirmation and commit. Testing one fully reporting and one silent provider misses a partially reported turn. | Open removal for a Secondary with only its idle Coordinator. Register a new Drone on that node before confirming. Verify the server rechecks registrations and the rejected removal preserves membership and both instances. Sum the two-turn token fixture above against the chosen coverage rule. |
| [Hangar CLI](../PLANS/HANGAR_CLI.md) | Many short transcript entries meet the paging and latency targets even if a single entry freezes the terminal. A dirty profile switch does not exercise an already submitted write. | Use one entry larger than the reader budget, measure input-to-paint and retained bytes while traversing it, then exercise the lost response and deployment replacement case. |
| [File Store web](../PLANS/FILE_STORE_WEB.md) | A File Store fixture can handcraft a deep link that no actual producer emits. An alias-selection test in the same tab can pass through local state. | Generate two links from distinct Formation attachment references to the same bytes. Open each in a fresh tab under a deployment path prefix, reload, download, and compare both filenames and hashes. |
| [File Store CLI](../PLANS/FILE_STORE_CLI.md) | Network interruption, hash mismatch and destination collision all pass when storage is healthy. None exercises a local write failure after partial data has reached the temporary file. | Use an isolated, capacity-limited destination with an existing file. Approve replacement and exhaust space mid-transfer. Check that the original bytes survive, the partial file is handled, the error identifies the local destination, and a retry after freeing space succeeds. |
| [Formation web](../PLANS/FORMATION_WEB.md) | A mean masquerading as a median passes the specified fixture. Durations of 1 and 3 hours yield 2 hours under both calculations. A static drill-down can also pass while a live one changes snapshots. | Keep the even-sized fixture and add Done durations of 1, 3 and 20 hours. Median is **3 h**, mean **8 h**. Move a Task after rendering the status report and test drill-down with both a valid and an expired snapshot. |
| [Formation CLI](../PLANS/FORMATION_CLI.md) | A fixture with every Task status passes even if an uncertain dispatch is indistinguishable from an ordinary queue wait. The CLI also inherits the web fixture's median blind spot. | Feed Created → accepted → uncertain for one dispatch. Check the Commander can identify the held delivery, the card stays Created, and the working count stays flat. Supply an eligible connector-confirmed start twice and verify one transition. Run the skewed duration fixture through the terminal report. |

The shared browser checks sample the landing view, form and detail overlay in each theme. A hard-coded report chart or transcript can escape that sample. Include Formation Reports and Hangar Conversations when checking all six palettes, with keyboard focus and labeled statuses visible. For the terminal shell, add the noninteractive branch explicitly. Redirect output for a normal launch, help and version, and check for plain output with no terminal-mode changes. Both expectations already exist in the shared specs. [Web themes](../FE_SPECS/INDEX.md#six-whole-app-themes) · [Terminal startup](../CLI_SPECS/INDEX.md#screen-and-controls)

The first two specification findings affect operational decisions and write targeting. They warrant resolution before live integration. The median and combined-role fixtures can strengthen the plans immediately using behavior the product already defines.
