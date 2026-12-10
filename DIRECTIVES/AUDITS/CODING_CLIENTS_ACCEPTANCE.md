# Wingman Coding acceptance

The [Coding clients plan](../PLANS/CODING_CLIENTS.md) was exercised using a
disposable PostgreSQL database, HTTPS services on Atlantis and Endurance, and
the Coding clients installed independently on Atlantis. The administrative
webapps were absent from the test deployment. Both native executables report
version `0.1.0`. The browser ran the production Vite bundle.

| Check | Evidence |
| --- | --- |
| Physical fleet and direct work | Both Hangar nodes appeared in the directory. The browser started a turn on Endurance through Atlantis, the installed GTK app displayed the pending request, and the installed terminal approved it. After reconnecting, the browser read the committed result. A second run approved a remote request in GTK and opened its result in tmux. |
| Current-build physical rerun | The web bundle and independently installed desktop and terminal clients on Atlantis reopened the same Conversation from a real Endurance turn. The owner rejected a late interrupt and an interrupt addressed to a different instance while a new approval stayed live. Stopping and restarting Endurance preserved the original result ID. Both Hangar nodes used the current Project receipt schema. |
| Physical owner outage | Stopping the isolated Endurance Hangar produced an unavailable live stream while Atlantis still served the stored Conversation. Restarting Endurance preserved the exact result entry. |
| Physical managed work | A browser request went through Formation to a real OpenCode Project Manager on Atlantis. Its receipt linked one Task. An Endurance Drone completed it, and the browser reopened the receipt and the Drone's Conversation. |
| Coordinator receipts | A live OpenCode Coordinator turn on an isolated Atlantis stack committed one Project and one manager request, and the manager completed it. A service test verified that an unrelated request with the same key stays out of the turn receipt and that a rejected manager turn preserves the Project receipt. The Coding browser test verified that the two statuses render separately. |
| Physical attachment | The browser uploaded bytes to File Store and sent the attachment to Endurance. The saved Conversation contained the original filename and verified hash, and File Store returned the same bytes. |
| Approval race | The browser and terminal submitted opposite answers to the same live OpenCode approval on Atlantis. The barrier released both requests together. Hangar returned one acceptance and one conflict, stored one answer, and the OpenCode export recorded a denied read. The browser, terminal and GTK client displayed the same decision. |
| Lost acknowledgement | The browser's response was dropped after real Hangar turn admission on Atlantis. It recovered the same request and input entry, then reopened the committed result. The native OpenCode export contained one user message for that turn. A browser fixture separately tests a dropped Project request response. |
| Owner, workflow and destination | Backend tests cover uncertain provider outcomes and stale controls. A Coordinator with Telegram and Discord destinations sent its ordinary chat replies to their sources and kept the Coding reply in the Conversation. Formation tested a comment addressed to the Tester during handoff, two separate pending Task questions, and explicit resumption. |
| Clients and themes | Nine Chromium tests cover the prefixed build, deep links, narrow layout, all six saved themes, File Store attachments and targeted live and managed commands, including uploading an attachment with an exact Task answer. Native checks used the installed GTK launcher under Wayland and terminal PTYs and tmux. The shared Rust tests cover all six palettes at four color depths. The minimum contrast for the shared web body and muted text tokens across the background, surface and selection tokens was 4.72:1. |
| Native desktop interaction | Keyboard input selected all six themes in a private Wayland session. The app restored Solarized Dark on relaunch. The native file chooser accepted a keyboard-entered path, uploaded the file to the HTTPS fixture and displayed its filename. The fixture received bytes matching the selected file. |
| Terminal workload | At 10,000 records, 50 rows per request and 500 ms simulated API latency, p95 input-to-paint was 4.5 ms at 80×24 and 7.3 ms at 160×48. Both settled 30-second traces had zero redraws. |
| Installed connectors | Live release qualification passed for Codex and OpenCode. Both completed a real Formation Task and a direct Coding turn. The direct turn had one input and one result in its stored Conversation, the same receipt on replay and a matching live snapshot. OpenCode also passed dispatch reconnection, stop and resume, and steering. Claude Code support is implemented through the installed ACP adapter. Earlier fixture verification covered direct turns, native thread resumption and a Formation edit approval. |

The latest regression runs passed 473 backend tests, 91 Rust tests and nine
Coding browser tests. Twenty-three opt-in backend cases were skipped in the
default suite. Live connector tests ran separately with their opt-in flags.
Rust formatting and targeted Clippy, Python lint, and frontend lint and type
checks also passed. A follow-up run passed all 15 affected Formation annotation
and Hangar chat tests.

Physical fleet and workload logs are under
`/srv/build/wingman-coding.emCRhomw/physical/` on Atlantis. Key files include
`browser-cli.log`, `desktop-watch.log`, `terminal-approval.log`,
`project-read.log`, `outage-final.log`, `browser-attachment.log` and
`performance2.log`.
The same build directory contains the follow-up `project-launch-live.log`,
`claude-service-confirmed.log` and `web-task-attachments.log`. The desktop
test logs are `desktop-themes.5WP4Dcgi/output4.log` and
`desktop-themes.5WP4Dcgi/file-dialog-verified.log`.
The current-build approval race and lost-response evidence are in
`approval-race.UGZsq9no/`, including `race-responses.jsonl`,
`lost-ack-proof.json` and `native-export.json`.
The refreshed two-host run is under `current-fleet.NVHXe3QJ/` with
`browser.log`, `desktop.log`, `terminal.log`, `stale-control.json` and
`outage.log`.
The five passing Codex and OpenCode cases are under
`provider-release.Gv5V6GUX/`, with `test.log`, `controls.log` and
`qualification.json` for each case.

## Inspectable turns redesign

The element smoke check opened the same completed OpenCode turn in the Coding
webapp on Atlantis and the installed GTK and terminal clients. All three showed
the prompt, work summary, `hello.py` diff, test command and exit status, final
reply and composer. The terminal also opened the report in an 80×24 tmux pane
against the isolated Hangar. A separate real Codex turn showed a patch and
command evidence in web. Both providers used GPT-6.1 Terra.

The web smoke showed the searchable model and reasoning control and the
composer at 390 px. A snapshot fixture displayed the working indicator and
approval buttons. The canonical schema matched the migration path, and the
Atlantis backend and web unit served the example after migration 0048.

Captures and terminal output are under `/srv/build/wingman-coding-redesign/` on
Atlantis. The Commander owns the visual and interaction review.

## OpenCode Inbox and terminal layout, December 10

The reference, [visual specification](../PLANS/CODING_CLIENTS_LAYOUT.md) and screenshots use 100% scale. The Atlantis systemd-served webapp and installed native clients opened **Terminal tools**, a real OpenCode turn comparing tmux and Zellij. **Hello World CLI** was a separate real Codex turn. Both used GPT-6.1 Terra and completed with stored input and result entries. Visual captures use Solarized Dark unless labeled otherwise.

| Review | Before | After | Interaction |
| --- | --- | --- | --- |
| Web at 1440×900 | [Previous](references/coding-inbox/web-before.png) | [Inbox](references/coding-inbox/web.png) · [390 px](references/coding-inbox/web-narrow.png) | [Menu](references/coding-inbox/web-menu.png) · [Menu and sidebar recording](references/coding-inbox/inbox-motion.mp4) |
| GTK desktop | [Previous](references/coding-inbox/desktop-before.png) | [Inbox](references/coding-inbox/desktop.png) · [390 px](references/coding-inbox/desktop-narrow.png) | [Narrow drawer](references/coding-inbox/desktop-drawer.png) · [Menu](references/coding-inbox/desktop-menu.png) |
| Terminal in Kitty | [Previous](references/coding-inbox/cli-before.png) | [144×37](references/coding-inbox/cli.png) · [80×24](references/coding-inbox/cli-80.png) | [Threads](references/coding-inbox/cli-threads.png) · [Theme preview](references/coding-inbox/cli-theme.png) |

**Web geometry.** At 1440×900 the Inbox measured 240 px, the panel began at (248, 8), the 696 px reading area began at x492, and the 720×90 px composer began at (480, 790). The web and reference edges differed by at most 1 px. Thread rows measured 54 px, menu rows 28 px and menu corners 6 px. At 390 px the conversation and toolbar fit the viewport. The five measured body and secondary text pairings in each of the six themes exceeded 4.5:1. [Geometry overlay](references/coding-inbox/web-overlay.png)

**GTK geometry.** On private KDE Wayland at 1440×900, the panel opened at (248, 8), the reading column started at x492, and the 89 px composer ended 20 px from the window bottom. Its left and right strokes were within 2 px of the reference. The 570 px user bubble took two lines on the recorded Wingman prompt. Each thread row occupied 54 px. The installed app was checked with all six themes, at 450 px, and again at 390 px with the native drawer open and closed. The narrow toolbar shortens the model label. Model settings exposes the full value and effort. [Reference and GTK edges](references/coding-inbox/desktop-overlay.png)

**Terminal geometry.** OpenCode and Wingman displayed the same prompt and reply in Kitty with 10×24 px cells. On the 144×37 grid, the prompt text started at column 5, row 3. The table frame began at (5, 6) and the composer at (2, 30). At 80×24, the latest page showed the table at (5, 2), the composer at (2, 17) and the footer on row 22. These are zero-based coordinates. The reference and Wingman title, table rule bounds and composer matched on both grids. The overlay shows coincident structure in gray, reference-only pixels in pink and Wingman-only pixels in teal. The composer displays current thread settings. Committed replies show their recorded timestamp. [Same-turn overlay](references/coding-inbox/cli-overlay.png)

**Interaction checks.** The browser fixture used identical thread titles on Atlantis and Buran, a pending approval and 90 paragraphs of history. The multiline draft returned to its owner, and the selected paragraph returned to y=436.8125 px after switching threads and closing and reopening the Inbox. An installed terminal fixture returned to paragraph 66 on the latest page and paragraph 13 on an older page. It also exercised a pending approval, resize, off-page and remembered startup, empty fleet, literal Unicode paste, theme preview/cancel/save, indexed color and monochrome. These workflow fixtures are separate from the two live provider turns.

The Coding web suite passed 12 Chromium tests, TypeScript, ESLint and the prefixed production build. The systemd service read the development checkout. Additional theme captures, both-grid reference images, exact terminal text, live receipts and measurement logs are in `/srv/build/wingman-inbox/` on Atlantis.

The GTK fixture recovered the older transcript at the same 575 px offset with the multiline draft intact, kept a pending approval with its owner and ignored a delayed response from the previous thread. Escape returned focus to the editor. The installed native CLI and desktop launch through their existing client configuration. All 97 Rust workspace tests, formatting and strict Clippy passed.
