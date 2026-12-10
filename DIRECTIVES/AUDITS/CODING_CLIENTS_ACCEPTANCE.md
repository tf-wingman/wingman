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
