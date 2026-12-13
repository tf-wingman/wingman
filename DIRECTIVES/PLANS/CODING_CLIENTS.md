# Implement the three Wingman Coding clients

> Historical Wingman client plan. Air Command owns current client development.
> The original client paths are available at Wingman revision `eb5a854`.
> https://github.com/tf-wingman/air-command

Deliver one fleet-wide coding workspace as a TypeScript webapp, a native Rust Linux desktop app and a native Rust Linux terminal client. Each addresses an Agent Instance by its Wingman ID through the Wingman APIs. Only the owning Hangar node communicates with the native coding tool. A Commander can start a turn in one client, answer a pending approval in another and read the committed result in the third.

The [Coding client layout plan](CODING_CLIENTS_LAYOUT.md) defines the current startup, CLI session and Desktop Inbox targets. The [earlier workspace redesign](CODING_CLIENTS_UX.md) records turn activity, native interactions and cross-client workflows.

## Starting point

At `a89f32a`, Hangar provides a cluster-wide instance directory, owner-routed creation, model and effort settings, and paged Conversation history. The runtime supports Codex and OpenCode. Formation owns Projects, Tasks and dispatch. File Store owns immutable files. Hangar's administrative web and terminal clients provide read-only instance and transcript inspectors. This plan proposes an interactive Coding surface, a direct coding responsibility and the first Project Manager planning request. Record the agreed behavior in the owning specs before implementing those changes. [Agent Registry](../SPECS/HANGAR_AGENT_REGISTRY.md) · [Agent Harness](../SPECS/HANGAR_AGENT_HARNESS.md) · [Conversation](../SPECS/HANGAR_CONVERSATION.md) · [Open spec findings](../AUDITS/OPEN_SPEC_FINDINGS.md)

## Implementation and delegation

- **SOLID and DRY.** Keep turn admission in Hangar, Task rules in Formation and provider differences in the connectors. Clients render the actions their APIs expose. Reuse existing commands, profiles, theme tokens and test fixtures wherever their behavior fits.
- **KISS and YAGNI.** Implement the simplest path that passes the current milestone end to end. Add an abstraction when a second caller needs the same behavior or a concrete requirement demands it. Keep widgets and input handling local to each platform.
- **Ownership.** The main thread owns the shared contract, implements the coupled backend changes and runs cross-client acceptance. Admission, provider control and Conversation recording must agree on which turn a command affected. Delegate a client slice only when its API examples are usable, its files can be owned independently and doing it in parallel saves time. Give shared Rust code one owner while desktop and CLI work overlap.
- **One written brief per delegated assignment.** Before spawning a subagent, write its plan file and pass it the path. Include the deliverable and scope, files it owns, existing code to reuse, exact API examples and dependencies, ordered implementation tasks, test commands, acceptance cases and expected handoff evidence. In each brief, explicitly require **SOLID, DRY, KISS and YAGNI** and identify which abstractions would overengineer that assignment.
- **Handoff.** Let the assigned agent finish its slice and report once with commits, checks and unresolved issues. Ask it to flag a blocker or shared-contract change when discovered. Use completion notifications and integrate the result in the main thread. Routine polling and extra agents for status updates add coordination cost.

## Common feature set

| Workflow | Behavior in all three clients |
| --- | --- |
| Find an instance | Show all open Wingman-managed instances in one paged fleet view. “Open” includes idle instances and instances whose owner is offline. Show node, workspace, role, provider, activity, reachability and linked Project or Task. Keep ended instances accessible in history. |
| Start direct work | Select a node, its workspace, a compatible template and a harness. Open the resulting instance and its Conversation. Display the role and coding tool separately. |
| Continue work | Read earlier messages, send text and attachments, follow live activity, answer questions and approvals, and steer or interrupt where supported. Detaching a viewer leaves its turn running. |
| Work with the team | Address Wingman, a Coordinator or a Project Manager. Inspect a Drone and contribute to its assigned Task. Link to the actual Project, Task, instance or file returned by the owning service. |
| Inspect and recover | Show original Commander text, exact prepared input on demand, final results, errors, attachments and related Task entries. Preserve the draft after a failed send. On reconnect recover outstanding decisions, reconcile pending submissions and distinguish turn completion from Task completion. |

### Route input by responsibility

| Selected instance | Command and owner |
| --- | --- |
| Direct coding instance | Hangar admits a Commander turn on its bound thread. Add a distinct direct responsibility with compatible templates and harnesses. Keep direct instances out of Formation worker registration. Verify that existing Drone assignments, group bindings and node registration survive the upgrade. |
| Wingman or Coordinator | Hangar admits one Commander message. During that turn the agent can use Wingman service operations under its own identity and scope. A request to create a Project produces one service command with an authoritative receipt. The client displays the receipt and any subsequent delegation failure separately. |
| Project Manager | Implement Formation's proposed project request and allow either the Commander or an administrator agent to originate it. Formation records the origin and dispatches the request to that Project's PM. The PM can then create the first Drone Task through the existing Task API. |
| Drone | For assigned work, present **Comment on Task**, **Answer question** and applicable Task controls. Identify the active worker, even if the selected instance holds a different role. Send the answer against its exact Task and question entry. Resuming a paused Task and answering a provider approval are separate, explicitly targeted actions. An unassigned Drone remains available for inspection and assignment. |

Formation enforces immutable worker roles, lifetime Task binding, scope and handoffs. The Commander can create a separate direct instance from the same template for unrelated work. [Task lifecycle](../SPECS/FORMATION_TASK_LIFECYCLE.md) · [Project request proposal](BACKEND_DISPATCH.md#requests-that-precede-the-first-task)

## Implement the shared backend contract

1. **Directory and actions.** Add a server-side open/ended filter. Return the selected instance's Task binding, current turn, pending decisions and available actions. Derive actions from responsibility, owner reachability, active work and connector capabilities. Recheck eligibility when executing each command.
2. **Turn commands.** Extend the verified Hangar owner gateway to admit input, steer or interrupt a named turn, and answer a named request. Acknowledge admission after commit. Give each logical write an idempotency key and a receipt that the clients can recover at the original endpoint. Reject a changed request under the same key and stale controls targeting completed work. Hold an uncertain provider outcome until evidence establishes what happened.
3. **History and delivery.** Save the original client message and its origin. Commit the exact prepared input and pending turn before native execution. Record final output, questions, answers and errors in the instance's append-only PostgreSQL Conversation. Give coding-client turns an explicit reply destination so viewing or writing from Coding cannot cause a reply to go to the latest Telegram or Discord DM. Preserve cross-surface ordering, attachment readiness and Shared Memory source eligibility. [Chat Adapter](../SPECS/HANGAR_CHAT_ADAPTER.md) · [Shared Memory](../SPECS/HANGAR_SHARED_MEMORY.md)
4. **Live activity and approvals.** Use HTTPS commands and server-sent events for the selected instance. Extend the owner gateway to carry the stream. Pair the current snapshot with a cursor. On reconnect, replay buffered events or refresh the snapshot. Keep the live buffer bounded and reconcile the final stored Conversation entry by ID. Detailed native logs stay with the coding tool. Persist pending requests and their disposition. Accept one answer for a request that is still live. Distinguish a disconnected owner from confirmed thread loss.
5. **Coordination and attachments.** Reuse the owning service's operations and receipts for agent creation, Projects, Tasks and files. Show partial success when one operation commits and a later one fails. Use Formation for Task comments, answers, stop and resume. Upload files to File Store before submitting their hash and filename. Preserve links to unavailable services. Use configured API bases for service calls and `public_web_bases` for webapp links.
6. **Connector qualification.** Live acceptance covers Codex and OpenCode, including differences in steering and approval controls. Implement the Claude Code connector. Advertise a capability only when the owning node can execute it. A harness catalog entry alone establishes configuration availability.

## Implement and package the clients

| Deliverable | Implementation |
| --- | --- |
| TypeScript webapp | Add `frontend/apps/coding` using React, Vite and the existing `@wingman/ui` components. Reuse directory and transcript primitives. Give Coding its own landing route, preference keys and build. Support deep links, narrow and wide layouts, path prefixes, keyboard navigation and runtime `config.js`. Extend `scripts/setup-local` to configure and serve another web bundle backed by the existing services. |
| Native Linux desktop | Build a Rust GTK4 binary with native list, transcript, composer, file picker and approval dialogs. Keep network and stream work off the UI thread. Package the binary with a desktop launcher and confine GTK dependencies to this package so terminal installation and existing non-GUI builds remain independent. |
| Native Linux CLI | Build an independently installable full-screen Rust client using Ratatui, Crossterm and `wingman-terminal`. Support multiline editing and paste, keyboard-only use, optional mouse, resize, suspend/resume and clean terminal restoration. Follow the existing [terminal interaction contract](../CLI_SPECS/INDEX.md). |

Share wire examples and fixtures across all three clients. As the two Rust apps need the same HTTPS, profile, recovery or stream code, put that code in a renderer-independent crate. Start with the existing `wingman-terminal` implementations and preserve their callers.

Both native clients load the configured service URLs and CA settings from `wingman/clients.toml` under the user's config directory. Preserve the existing endpoint override order and keep Coding appearance preferences separate from the administrative clients. The webapp uses runtime configuration and the saved browser endpoint. Validate service kind and API major before enabling operations. A configured launch opens the Coding workspace using the thread-selection order in the layout plan. The fleet is reachable through the graphical Inbox or terminal thread switcher. [Existing native profiles](../../cli/README.md#install-and-connect) · [Web configuration](../../frontend/README.md)

## Six themes

Ship Material, Monokai Extended and Solarized in light and dark variants. Preserve the saved IDs `material-light`, `material-dark`, `monokai-light`, `monokai-dark`, `solarized-light` and `solarized-dark`. Reuse the existing semantic colors on web and terminal and map them onto native GTK widgets. Theme every screen, including the composer, selected instance, code blocks, activity and approval dialogs. Preserve artifact colors inside previews.

Web and desktop start with the system light/dark preference in Material and restore an explicit choice on launch. Terminal follows its Material Dark default, with truecolor, 256-color, ANSI-16 and monochrome support, including `NO_COLOR`. Test visible focus, selection and status cues independent of color, reduced motion, and 4.5:1 body-text contrast. [Web theme spec](../FE_SPECS/INDEX.md#six-whole-app-themes) · [Web palette](../../frontend/packages/ui/src/style.css) · [Terminal palette](../../cli/crates/wingman-terminal/src/theme.rs)

## Milestones and acceptance

See the [Coding clients acceptance record](../AUDITS/CODING_CLIENTS_ACCEPTANCE.md) for the implementation evidence and outstanding checks.

1. **Contract and fleet view.** Agree the responsibility rules and publish the wire examples. Install all three clients, open the same instance and stored Conversation through each, and verify all six theme choices.
2. **One direct thread across three clients.** Start a turn in web, watch it from desktop, answer a pending request from the CLI, then reconnect in web and read the committed result. Include attachment handling, recovery and reply routing.
3. **Managed work and providers.** Send a project request, observe the PM create a Task, open its worker and answer an identified Task question. Inspect the service receipts from every client. Run the applicable direct and managed journeys against Codex and OpenCode.
4. **Fleet release.** Install the three release artifacts independently and test against two physical Hangar nodes. Run at least one client away from the owner, with the administrative webapps stopped. Record installed versions and distinguish simulated-node results from the physical fleet run.

| Release check | Evidence required |
| --- | --- |
| Lost acknowledgement | Drop the response after a turn or Project command commits. Recover the same receipt and verify one native turn or one Project. An uncertain provider outcome stays visible. |
| Competing decisions | Show one approval in three clients and race two answers. Verify one decision reaches the provider and the same disposition appears in all clients. |
| Correct owner and turn | Switch threads during streaming, send a late interrupt and take the owning node offline. Verify the control cannot reach the next turn or another instance, stored history remains readable and reconnect does not duplicate the final message. |
| Correct workflow and destination | Comment during a Drone handoff, answer one of two pending Task questions and message a Coordinator with active chat accounts. Verify Task attribution, question ID, explicit resumption and delivery through the intended surface. |
| Platform behavior | Check web deep links, keyboard focus and narrow layouts. Test desktop keyboard operation, file dialogs and launch from its installed desktop entry. Test the CLI in a regular terminal and tmux, including clean restoration. Exercise all themes and supported terminal color depths. |
| Terminal responsiveness | Run the existing workload at 80×24 and 160×48 with 10,000 records, pages of at most 100 and 500 ms simulated API latency. Target p95 local input-to-paint below 50 ms and zero animation redraws in a settled 30-second idle trace with motion off. |
