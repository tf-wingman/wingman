# Native desktop assignment

**Owner** — GTK client agent. Start with the [Inbox specification and reference images](../CODING_CLIENTS_LAYOUT.md). Work in `cli/apps/coding-desktop`. The integration owner maintains the shared reply parser, streaming table renderer and common visual evidence.

## Build

- [x] Open an explicit thread first, then the saved thread for the connected deployment, then an open fleet entry. Provide New thread on an empty fleet. Restore focus to a writable composer.
- [x] At 1440×900 place the panel at (248, 8), center the reading column beside the Inbox, and use 54 px rows with workspace and owner. Show local drafts once. Keep search, next page, ended history, disconnection and unavailable-owner states reachable.
- [x] Bound long prompt bubbles near 570 px, right-align short prompts, and keep prepared input accessible. Align replies and work details to x492. Verify table height from an actual two-row reply.
- [x] Place the 720 px one-line composer at x480, about 20 px from the bottom, targeting 88–90 px height. Keep role, model, effort, file attachment and send reachable as it narrows or grows.
- [x] At narrow widths use a dismissible Inbox drawer. Use native popovers, keyboard dismissal, focus return, native text selection and the system animation preference. Retain direct, approval and managed actions.
- [x] Preserve the draft, pending action, transcript page and position for the selected deployment and thread. Resolve duplicate titles by identity. Protect restoration against a slower response from the previous thread.

## Demonstrate and hand back

- [x] Run the installed binary on a private Wayland display. Capture wide and narrow Solarized, the thread menu and all six saved themes. Measure panel, reading and composer edges against the reference (4 logical px tolerance). Check the narrow screenshot for clipped controls.
- [x] Switch between identically named threads on two nodes with a multiline draft and a pending approval. Test a long reply scrolled above bottom and an older page. Open the drawer or menu, switch back and verify the same passage and draft.
- [x] Run applicable Cargo formatting, tests and Clippy. Check the diff and commit only owned changes. Leave captures, measurements and workflow results in `/srv/build/wingman-inbox/desktop/`. Report commits, evidence, and any measurable exceptions in one handback.

Apply SOLID, DRY, KISS and YAGNI. Reuse existing GTK widgets, Wingman API actions and preferences. Add abstractions only where actual callers need them. Work independently through the checklist and report when finished or when a concrete blocker requires a decision.

The installed GTK client was checked on a private Wayland display. Captures, pixel measurements, and interaction results are in `/srv/build/wingman-inbox/desktop/verification.md`. The narrow toolbar shortens the model summary when space is limited. Its settings control still exposes the full model and effort.
