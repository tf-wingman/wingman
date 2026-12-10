# Web assignment

**Owner** — React client agent. Follow the [Inbox specification and desktop references](../CODING_CLIENTS_LAYOUT.md). Work in `frontend/apps/coding` and its Playwright suite. The integration owner maintains transcript rendering, reading-position acceptance and shared evidence.

## Build and verify

- [x] Preserve deep links and Back. Otherwise restore the last open thread for this connection or open the first available thread. Keep New thread reachable on an empty fleet and focus a writable composer.
- [x] Build a 240 px Inbox with 54 px entries, clear title, workspace, owner and one selected row. Render local drafts once. Search title, workspace and node, continue paging and expose ended history through the menu.
- [x] Center the session beside the Inbox. At 1440×900 measure the panel at x248, reading edge at x492 and 720 px composer at x480. Right-align the user bubble and keep the reply and collapsed work left-aligned.
- [x] Integrate role, provider/model, supported effort, attachment and send in the composer. Preserve existing direct and managed actions, pending approval, retry and file access. Retain drafts through navigation.
- [x] Match the six palettes, font, menu rows, radii, selection and short sidebar transition. Exercise keyboard focus and dismissal. At 390 px test open and closed drawer, menu positioning and document width.
- [x] Exercise the normal systemd-served webapp. Capture actual wide and narrow layouts, all themes, menu, motion, reference overlay and measured contrast. Run TypeScript, ESLint, production build and Coding Playwright tests. Commit owned changes.

Apply SOLID, DRY, KISS and YAGNI. Reuse Wingman actions and routes, keep styles scoped to Coding, and avoid introducing a framework for the Inbox. Hand back once with commits, evidence and exceptions. Completed measurements and screenshots are in `/srv/build/wingman-inbox/web/`.
