# Wingman Coding acceptance

The [Coding clients plan](../PLANS/CODING_CLIENTS.md) was exercised using a
disposable PostgreSQL database, HTTPS services on Atlantis and Endurance, and
the Coding clients installed independently on Atlantis. The administrative
webapps were absent from the test deployment. Both native executables report
version `0.1.0`. The browser ran the production Vite bundle.

| Check | Evidence |
| --- | --- |
| Physical fleet and direct work | Both Hangar nodes appeared in the directory. The browser started a turn on Endurance through Atlantis, the installed GTK app displayed the pending request, and the installed terminal approved it. After reconnecting, the browser read the committed result. A second run approved a remote request in GTK and opened its result in tmux. |
| Physical owner outage | Stopping the isolated Endurance Hangar produced an unavailable live stream while Atlantis still served the stored Conversation. Restarting Endurance preserved the exact result entry. |
| Physical managed work | A browser request went through Formation to a real OpenCode Project Manager on Atlantis. Its receipt linked one Task. An Endurance Drone completed it, and the browser reopened the receipt and the Drone's Conversation. |
| Coordinator receipts | A live OpenCode Coordinator turn on an isolated Atlantis stack committed one Project and one manager request, and the manager completed it. A service test verified that an unrelated request with the same key stays out of the turn receipt and that a rejected manager turn preserves the Project receipt. The Coding browser test verified that the two statuses render separately. |
| Physical attachment | The browser uploaded bytes to File Store and sent the attachment to Endurance. The saved Conversation contained the original filename and verified hash, and File Store returned the same bytes. |
| Admission, recovery and routing | Backend tests cover exact replay, uncertain provider outcomes, stale controls, one stored decision from competing answers, and no bot replies for Coding input. Browser fixtures exercise a dropped admission response and a dropped Project request response. Formation tests cover handoff attribution, two separate pending Task questions, and explicit resumption. |
| Clients and themes | Nine Chromium tests cover the prefixed build, deep links, narrow layout, all six saved themes, File Store attachments and targeted live and managed commands, including uploading an attachment with an exact Task answer. Native checks used the installed GTK launcher under Wayland and terminal PTYs and tmux. The shared Rust tests cover all six palettes at four color depths. The minimum contrast for the shared web body and muted text tokens across the background, surface and selection tokens was 4.72:1. |
| Native desktop interaction | Keyboard input selected all six themes in a private Wayland session. The app restored Solarized Dark on relaunch. The native file chooser accepted a keyboard-entered path, uploaded the file to the HTTPS fixture and displayed its filename. The fixture received bytes matching the selected file. |
| Terminal workload | At 10,000 records, 50 rows per request and 500 ms simulated API latency, p95 input-to-paint was 4.5 ms at 80×24 and 7.3 ms at 160×48. Both settled 30-second traces had zero redraws. |
| Installed connectors | Live Codex and OpenCode checks passed. The Codex native Formation test also completed a real Task. The installed Claude ACP bridge opened and resumed the same native thread using a synthetic model endpoint. The same fixture also drove a Formation Task through a Claude edit approval and a direct Coding turn through Hangar, verifying the saved Conversations and receipt replay. Authenticated Claude Code qualification remains pending because the tested hosts have no usable Claude sign-in. |

The latest regression runs passed 473 backend tests, 91 Rust tests and nine
Coding browser tests. Twenty-three opt-in backend cases were skipped in the
default suite. Live connector tests ran separately with their opt-in flags.
Rust formatting and targeted Clippy, Python lint, and frontend lint and type
checks also passed.

Physical fleet and workload logs are under
`/srv/build/wingman-coding.emCRhomw/physical/` on Atlantis. Key files include
`browser-cli.log`, `desktop-watch.log`, `terminal-approval.log`,
`project-read.log`, `outage-final.log`, `browser-attachment.log` and
`performance2.log`.
The same build directory contains the follow-up `project-launch-live.log`,
`claude-service-confirmed.log` and `web-task-attachments.log`. The desktop
test logs are `desktop-themes.5WP4Dcgi/output4.log` and
`desktop-themes.5WP4Dcgi/file-dialog-verified.log`.
