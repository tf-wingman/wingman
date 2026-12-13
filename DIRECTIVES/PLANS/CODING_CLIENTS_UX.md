# Wingman Coding workspace redesign

> Historical Wingman client plan. Air Command owns current client development.
> The original client paths are available at Wingman revision `eb5a854`.
> https://github.com/tf-wingman/air-command

For the current home and session layout, follow [Match the OpenCode session screen and Desktop Inbox](CODING_CLIENTS_LAYOUT.md). It supersedes this plan's startup, sidebar, typography, composition and palette decisions. The turn evidence and workflow sections below remain the implementation record.

Deliver a coding workspace for web, GTK and the terminal in which a Commander can find an open thread on any node, follow the agent's work, inspect a change and continue typing. The first release should make one common task excellent on all three clients. Use the existing [Coding clients plan](CODING_CLIENTS.md) for fleet, provider and workflow requirements.

## What the reference actually does

I inspected screenshots of the same GPT-6.1 Terra assignment in OpenCode Desktop, OpenCode CLI and Wingman web. Each run created `hello.py`, added a unittest and ran it. I also inspected Wingman's GTK capture, mobile capture and terminal screen dump. The latter three illustrate the current layouts on other turns.

| | What is visible | Design decision for Wingman |
| --- | --- | --- |
| OpenCode Desktop | At 1440 px wide, the composer occupies about 720 px. The prompt sits at the right of that column in a neutral tint. The activity line and unboxed reply share the left edge. Opening the work line reveals the files and shell command. Opening a file reveals the added line in place. | Use one reading column and two levels of disclosure. Give an inspected line of code more emphasis than routine metadata. |
| OpenCode CLI | The prompt and composer have a shallow fill and a left rule. Between them sit a one-line work summary and a reply with filenames and commands picked out in monospace color. The context sidebar can close. The model stays with the cursor. | Use the terminal's own units, typography and key conventions. Spend rows on the conversation and let the reader reclaim the sidebar. |
| Wingman web | The centered composer and right-aligned prompt already work. On the same successful test, the expandable item is “Prepared input”. The assistant claims the test passed, but the reader cannot inspect the command or the edit. Idle status repeats in the heading and fleet. | Keep the alignment. Change what the reader can discover on the first click. |
| Wingman GTK and CLI | GTK gives “Conversation”, “Latest entries”, navigation controls and composer buttons considerable weight. The CLI gives metadata four or more lines, reserves a separate area for live text and uses one toggle for activity and prepared instructions. | Give the turn one title, one place to read live and final output, and a disclosure scoped to the selected item. |

Reference captures on Atlantis are under `/srv/build/wingman-opencode-review/`. Compare `opencode-desktop-hello.png`, `opencode-desktop-running.png`, `opencode-desktop-diff.png`, `opencode-desktop-model-picker.png`, `opencode-cli-compact.png`, `opencode-cli-hello.png` and `wingman-web-hello.png`. The GTK, mobile and terminal baselines are in `/srv/build/wingman-coding-ux/`.

### What to learn from the frontend source

The inspected OpenCode checkout is pinned below. The screenshots show the installed applications. The checkout is a separately identified design reference.

| Source in OpenCode | How it is built | Wingman application |
| --- | --- | --- |
| `packages/desktop/src/renderer/desktop-app.tsx`, `packages/app/src/session/screen.tsx` | Electron hosts the Solid application. The session screen composes the timeline, composer and optional panels. | Keep React, native GTK4/libadwaita and Ratatui. Give them the same information hierarchy while each handles input, layout and focus natively. |
| `packages/app/src/session/timeline/message-timeline.tsx`, `packages/session-ui/src/timeline/place.ts`, `packages/session-ui/src/timeline-next/tools/context-group.tsx` | Message parts are classified and placed into rows. Activity groups have their own open state. The view separately handles following the tail. | Give each turn and work item a stable identity. A late status update should update one row without closing a diff or moving a reader. |
| `packages/app/src/providers/models/select-dialog.tsx`, `packages/ui/src/theme/v2/mapping.ts` | The picker navigates filtered results with the keyboard. Theme roles distinguish canvas, layers, readable text, focus and states. | Search the owner node's model choices from the composer. Reuse Wingman's six palettes and assign each color a consistent job. |
| `packages/tui/src/routes/session/activity-summary.ts`, `group-view.tsx` in the same directory, `packages/tui/src/component/prompt/index.tsx` | Solid and OpenTUI render terminal-native groups, operation counts and a prompt with model context. | Render styled Ratatui spans and individually expandable work. Keep the model and the send shortcut close to the editor. |

The source review used commit `7cfe71d1`. https://github.com/anomalyco/opencode/tree/7cfe71d1c33f861f7819e6d691dc93f15b213f9d

## Design the screen around the turn

Wingman's distinguishing detail is **where the work is happening**. Use a compact thread title with the owner node and workspace basename. In the fleet, show the owner on each row so two identically named threads are distinguishable. Put the full remote path, endpoint, IDs and connection settings in Details or Preferences. Keep the deployment identifiable in the compact shell header and surface disconnection where it affects an action.

This sketch shows a direct thread with the fleet rail closed and the work expanded.

```text
Threads     Hello World  /  atlantis · hello                         Details

                             Create hello.py and test its exact output.

            ▾ 2 files changed · 1 command
              ▾ hello.py                                Created
                + print("Hello, world!")
              ▸ test_hello.py                           Created
              ▸ python -m unittest -v                   Exit 0

            Added hello.py and its test. One test passed.

            ┌─────────────────────────────────────────────────┐
            │ Ask a follow-up…                                │
            │ Attach       OpenCode · GPT-6.1 Terra       Send │
            └─────────────────────────────────────────────────┘
```

For an 80-column terminal, spend the horizontal space on the task. This compact arrangement leaves the rest of a 24-row pane for scrollback.

```text
Wingman Coding  /  Hello World                          atlantis · hello

  ▏Create hello.py and test its exact output.

    ▸ 2 files changed · 1 command
    Added hello.py and its test. One test passed.

  ▏Ask a follow-up…
  ▏OpenCode · GPT-6.1 Terra                                 Ctrl-S Send
 Esc Threads                                            Ctrl-P Actions
```

Use the title row and a one-line footer even when the terminal is short. Grow the editor only as the draft needs it. With focus in the reader, Enter or a click expands the selected work item. Inside the editor, printable keys and paste go into the draft. The metadata for an inspected command can use the freed transcript space without moving the composer.

### Fleet, thread and composer

- **Starting and switching.** A configured launch opens the paged fleet of open instances across nodes. A deep link opens its selected thread. Show the thread name first and owner/role or tool second. Reserve prominent status for running, awaiting input, offline, failed and uncertain. Keep ended threads reachable. Offer a rail toggle in a wide thread and remember its position for the session. A narrow screen opens one thread with Back. Returning to the fleet restores the selected row, page and scroll.
- **Empty and disconnected views.** An empty fleet offers New thread. A new direct thread puts focus in the composer and shows the chosen node and workspace. A failed refresh preserves the last successfully loaded rows and offers Retry with the observation time.
- **Starting work.** New thread presents the owner node, remote workspace and role first. Show the compatible tool and its default model beside them. Offer a harness choice when multiple profiles matter. Reuse the creation, compatibility and settings APIs. Preserve required fields and the user's choices when creation fails.
- **Reading.** Keep the original prompt distinct from the agent's answer. Render paragraphs, lists, inline code, code blocks and selectable text. Put exact prepared input, full timestamps and IDs under turn details. Keep actor attribution visible when several people or agents participate. Offer copy for replies, paths and commands. A filename with recorded evidence opens that turn's read-only diff. An unlinked filename remains selectable text. Use authoritative references for Wingman files, Projects and Tasks.
- **Typing.** Use one bottom composer, initially one or two lines, growing to a capped height. Put attachments, the tool/model control and Send inside it. Keep familiar submit shortcuts and multiline paste. On web keep Ctrl/Cmd+Enter to send, in the terminal keep Ctrl-S and Enter for newline. Provide Ctrl+Enter and a native send button in GTK. Retain a thread's draft and staged attachment references across switches and failed submissions. Keep the existing idempotent recovery action for an unacknowledged write.
- **Model choice.** Open a searchable list from the visible model name. Show human-readable model names, provider grouping when known, and exact IDs in details. Selecting a model exposes only its supported effort values. Commit model and effort together, then return focus to the editor. Use the same picker for creation and eligible idle direct threads. New instances can choose a different coding tool. Existing threads keep their native connector. Preserve the current selection across a catalog failure and show a revision conflict before saving over another client's change.

### Visual and interaction rules

| Surface | Implementation target |
| --- | --- |
| Graphical composition | Combine product and thread navigation in a single shallow header. Use an approximately 720–800 logical-pixel reading column at ordinary desktop scale. Align its left edge with the reply, activity and composer. Cap the prompt at roughly four-fifths of the column. Start with 12–16 px inside the composer and 24–32 px between turns. Use the available width and 12–16 px gutters on phones. Let long diffs scroll within their own area. |
| Type and surfaces | Use existing Geist and IBM Plex Mono on web, the user's interface and monospace fonts in GTK, and the terminal's own font. Start with 15–16 px graphical body text and a comfortable line height. Keep code indentation intact. Give the canvas, prompt tint and editable composer distinct treatments. Use a fine divider at a navigational boundary and a visible focus outline on the active control. |
| Color | Reserve the theme accent for selection, focus and actionable references. Use restrained foregrounds and a quiet neutral prompt tint so everything does not look selected. Pair diff color with literal `+`/`−` and status words. Keep Material's neutral canvas and indigo accent, Monokai Extended's warm surfaces and plum or pink accent, and Solarized's ivory or teal canvas and blue accent. Map the same roles onto popovers and diffs. Keep saved choices, system defaults, terminal color-depth fallbacks and `NO_COLOR`. |
| Motion and input | Expand at the selected row. Follow incoming work only while the reader is at the live edge. Otherwise offer “Jump to latest”. Preserve scroll anchor, draft and keyboard focus when rows arrive, a file expands, the viewport resizes or a decision closes in another client. Keep all disclosures and actions keyboard reachable, label icon buttons, announce meaningful state changes once and respect reduced motion. |

### What changes during a turn

| Situation | What the Commander sees and can do |
| --- | --- |
| Accepted, then working | Show a single working indicator until the first evidence arrives. Replace it with the current operation when known. Stream the answer in its eventual location. Offer targeted steer or interrupt only when Hangar permits it. Preserve a typed follow-up across those transitions. |
| Completed work | Collapse ordinary work into a factual summary such as “2 files changed · 1 command”. Count distinct changed files and command invocations separately. Opening the summary reveals ordered items. Opening an item shows the available diff, command, exit status and short output excerpt. A text-only turn uses just prompt and reply. |
| Needs a decision | Place the live question or approval above the composer with its offered choices, subject and target. Make it reachable immediately from the fleet state. Reconcile the recorded disposition if another client answers first. |
| Failed, interrupted or offline | Keep the failing operation or turn error visible with the available reason. Retain earlier successful work. Show pending interruption until Hangar confirms it. On owner loss preserve committed history, mark live state unavailable and reopen from a fresh snapshot when reachable. |
| Managed work | A Coordinator can return a committed Project receipt and a separate delegation failure. A Project Manager request and a Drone Task comment or answer use their existing Formation flows. Show the Project, Task and active worker where they identify what the user is acting on. A completed coding turn and an accepted Task have separate status. |

## Provide real work evidence through Hangar

Wingman currently stores prompts and outcomes. Hangar's selected-instance SSE sends replacement snapshots with bounded live text and pending decisions. Its OpenCode connector sees tool-call notifications but forwards assistant text to the live view. Its Codex connector also forwards text deltas. The [Conversation spec](../SPECS/HANGAR_CONVERSATION.md) explicitly assigns detailed tool logs to the provider. Historical cross-client diff inspection requires a deliberate extension to that scope. [Hangar API](../SPECS/HANGAR_API.md)

1. **Agree the small contract.** Extend Conversation and the Hangar API with bounded, user-visible work for a named turn. Start with file changes and commands. Carry stable item identity, order, operation and observed state. File items may include changed paths and patch excerpts. Commands may include their display text, exit code and an output excerpt. Define byte and item caps, omitted-item counts and truncation markers. Accept absence of evidence for old history and providers with fewer fields.
2. **Translate once on the owner.** Map OpenCode ACP tool calls/updates and Codex item start/completion into that contract. Merge partial or repeated updates by instance, turn and provider item ID. Keep parent and child sessions isolated. Count a multi-file patch once as an operation while listing each evidenced file. Use structured facts from the adapter. An assistant sentence about passing tests stays an assistant sentence. For other implemented connectors, map the fields they actually provide and use ordinary text turns elsewhere.
3. **Reuse delivery and storage.** Add compact current work to the existing selected-instance snapshot. Expose settled summaries alongside the corresponding Conversation entry, keyed by turn and entry IDs across page boundaries. A small Hangar-owned migration can add a bounded nullable work record to the existing turn. Save it with normal and abnormal outcomes. Treat evidence from a crash before finalization as partial or unavailable. Load expanded detail through a scoped Hangar read on demand. During a turn, the owning node supplies the available excerpt. After commit, the saved detail is readable through a reachable peer even when the owner is offline. Keep large diffs out of snapshot refreshes and history lists. The clients continue to use Wingman APIs exclusively.
4. **Retain only what the UI uses.** Store approved display fields and bounded excerpts. Raw protocol payloads, private reasoning and provider logs stay at the provider. Render remote paths and output as inert text, remove terminal control sequences and escape graphical markup. A remote file reference identifies work on its owning node. Expand its captured diff without opening a local pathname. Preserve the existing final-output reconciliation, approval IDs, actor attribution and write recovery.

## Implement in four increments

1. **Establish the target on the real web route.** The main thread owns the contract and representative fixtures. Compose a completed turn, its expanded diff and a pending approval. Review at desktop and phone widths, sketch the terminal in cells and check the GTK column in a real window. Advance once a reviewer can locate the node, changed line, test result, next input and outstanding decision on the appropriate screens.
2. **Prove one live turn through Hangar and React.** Implement connector translation, persistence and snapshot changes. Wire the React timeline and composer to one real OpenCode turn, then Codex. Reuse the existing fleet, managed controls and upload flows. Watch an operation, expand its evidence, reopen through another Hangar and see the same committed reply once. A failed command must be visible with the work group closed.
3. **Bring the native clients to parity.** Give shared Rust wire types, evidence parsing and fixtures one owner in `cli/crates/wingman-client`. In GTK, reuse the adaptive native sidebar and clamped reading column. Add focusable disclosures, selectable monospace diffs and a searchable native picker. Keep widgets keyed by identity across live refreshes. In Ratatui, replace the flattened transcript and separate live box with styled rows, local disclosure and a compact composer. Use a foldable rail at 120+ columns and one main pane at 80–119. Verify in both installed apps that an open file, a second collapsed file, a draft, the cursor and the scroll position all survive a live update.
4. **Review and release all three.** Finish the fleet, decision, managed-work and theme journeys. Exercise the systemd-served webapp and independently installed binaries using their normal configurations. Capture and review the actual running, finished and failure states, fix visible regressions and record the accepted comparison in the existing Coding audit.

Primary Wingman edit points are [web layout](../../frontend/apps/coding/src/coding.css), [web transcript](../../frontend/apps/coding/src/transcript.tsx), [web picker](../../frontend/apps/coding/src/model-settings.tsx), [GTK composition](../../cli/apps/coding-desktop/src/app.rs), [terminal layout](../../cli/apps/coding/src/view.rs), [shared Rust transcript](../../cli/crates/wingman-client/src/coding/transcript.rs) and [Hangar live state](../../backend/services/hangar/src/hangar/agent_harness/api.py). Use the delegation rules in the parent plan if parallelizing the native slices. Share contract examples, fixtures and Rust data logic. Keep platform widgets local. Apply SOLID, DRY, KISS and YAGNI at those boundaries.

## Release evidence

- **Visual comparison.** Capture idle/finished, running, expanded diff, model search, approval and failure. Compare the identical Hello World turn side by side on web and installed GTK at desktop width, on web at 390 px, and in a real terminal at 80×24 and 160×48. Review light and dark at full size, smoke-test all six saved themes and test monochrome. Verify 4.5:1 body and secondary text contrast, visible focus, legible diffs, selectable text, zoom and keyboard-only access. A clipped filename must remain inspectable.
- **Truth of the turn.** Qualify live with Codex and OpenCode. Use the same two-file unittest task with Terra where the owner advertises it. Run a separately failing command. Inspect a real patch line and compare the displayed result with available provider evidence. Exercise text-only, repeated events, sparse metadata, truncated output and old turns with fixtures. Implement the other supported adapters without adding them to live qualification.
- **Workflow under pressure.** Start in one client, inspect in another, answer from the third. Reconnect mid-tool and after commit. Switch threads with a draft and a pending decision, scroll up during streaming, take the owner offline, and open old history with a page boundary inside the turn. A replay cannot duplicate a command, reply or action. A failed delegation must leave its committed Project receipt accessible.
- **Desktop and terminal ergonomics.** Launch the installed GTK entry under Wayland and exercise resize, picker, focus restoration and native file selection. In a terminal and tmux, exercise literal paste, wide characters, disclosure, resize, suspend/resume and exit. Retain the existing terminal target of p95 local input-to-paint below 50 ms under the specified delayed-network workload and zero settled redraws in 30 seconds with motion off. [Terminal specification](../CLI_SPECS/INDEX.md)

The first release is complete when the Commander can answer **what changed, did the command succeed, and where do I continue** from the thread, on every client, using the same saved evidence.
