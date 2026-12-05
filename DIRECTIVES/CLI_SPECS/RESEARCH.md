# Terminal UI source review

Shallow clones of both upstream repositories were inspected in /tmp. The revisions below identify the source used for these design decisions.

## Codex CLI

Revision `dba4920b862478979ea97a4cc77b9e0a4fd8b0af`. The Rust TUI uses Ratatui for cell layout and Crossterm for terminal modes and input.

| Concern | Observed implementation | Application to Wingman |
| --- | --- | --- |
| Full screen | AlternateScreen records the modes actually enabled, including partial setup, sequences keyboard/pointer setup on entry and releases them when leaving or yielding the terminal. | Keep one terminal owner and a restoration path for exit, errors and suspension. |
| Sidebar | The sidebar retains content and focus across hide/show. Input tracks the target and painted rectangle at press time and validates activation against current state. | Preserve selected resource ID when the layout collapses. Ignore a release on a different row after refresh or resize. |
| Effects | FrameRequester coalesces immediate and scheduled draw requests. Shimmer uses elapsed time, terminal foreground/background and a dim/bold fallback at lower color depths. | Schedule redraws from events, animate only visible pending work and offer a static state. |

Source files at the inspected revision

https://github.com/openai/codex/blob/dba4920b862478979ea97a4cc77b9e0a4fd8b0af/codex-rs/tui/src/tui/alternate_screen.rs

https://github.com/openai/codex/blob/dba4920b862478979ea97a4cc77b9e0a4fd8b0af/codex-rs/tui/src/app/sidebar.rs

https://github.com/openai/codex/blob/dba4920b862478979ea97a4cc77b9e0a4fd8b0af/codex-rs/tui/src/app/sidebar_input.rs

https://github.com/openai/codex/blob/dba4920b862478979ea97a4cc77b9e0a4fd8b0af/codex-rs/tui/src/tui/frame_requester.rs

https://github.com/openai/codex/blob/dba4920b862478979ea97a4cc77b9e0a4fd8b0af/codex-rs/tui/src/shimmer.rs

## OpenCode

Revision `7a7e07d172233c31e3c000020a8bbf8af34097d9`. The interactive app uses Solid components on the OpenTUI renderer.

| Concern | Observed implementation | Application to Wingman |
| --- | --- | --- |
| Full screen | The main app creates or adopts a renderer, configures target FPS and mouse handling, and scopes disposal and final flush to its lifetime. SessionFrame partitions the available terminal area. | Keep one full-screen shell while switching views. Run network work outside input dispatch. |
| Sidebar | The session frame uses available width to choose a docked sidebar or a right-aligned overlay. The sidebar has a header, a vertically scrollable body and a footer. | Keep navigation reachable at 80 columns while preserving room for the selected record. Scroll only the targeted pane. |
| Effects | OneCellSpinner drives a single-cell effect, can pause ticks and supplies a static glyph when animations are disabled. The source calls out hidden mounted effects that keep scheduling frames. | Release animation work when an overlay closes, a pane disappears or a request finishes. |

Source files at the inspected revision

https://github.com/anomalyco/opencode/blob/7a7e07d172233c31e3c000020a8bbf8af34097d9/packages/tui/src/app.tsx

https://github.com/anomalyco/opencode/blob/7a7e07d172233c31e3c000020a8bbf8af34097d9/packages/tui/src/component/session-frame.tsx

https://github.com/anomalyco/opencode/blob/7a7e07d172233c31e3c000020a8bbf8af34097d9/packages/tui/src/routes/session/sidebar.tsx

https://github.com/anomalyco/opencode/blob/7a7e07d172233c31e3c000020a8bbf8af34097d9/packages/tui/src/component/one-cell-spinner.tsx

## Stack decision

Plan three independently packaged Rust binaries using Ratatui, Crossterm and asynchronous HTTPS. A local shared crate can own terminal restoration, input dispatch, URL resolution, semantic colors and bounded paging. Rust allows each host to install its chosen executable without a web or JavaScript runtime. Borrow OpenCode's responsive layout and compact effects as interaction patterns. Keep contract fixtures shared with React through the wire format.
