# Full-screen service clients

Ship [Hangar](HANGAR.md), [File Store](FILE_STORE.md) and [Formation](FORMATION.md) as independently installable commands. Each opens its own service's landing view on an interactive terminal. The [source review](RESEARCH.md) records the renderer choice. The [backend requests](../NOTES/BE_4_FE.md) cover both surfaces.

## Choosing the remote service

```sh
wingman-hangar --url https://hangar.cluster.example/api/v1
wingman-file-store --url https://files.cluster.example/api/v1
wingman-formation --url https://formation.cluster.example/api/v1
```

An explicit `--url` takes priority over the service-specific environment variable (`WINGMAN_HANGAR_URL`, `WINGMAN_FILE_STORE_URL`, `WINGMAN_FORMATION_URL`). If neither is set, use the selected local profile's URL for that service. Preserve path prefixes. Profiles live under the user's config directory at `wingman/clients.toml`. Choose one with `--profile NAME`. The default profile is `default`. First use with no endpoint opens a connection form. Test with GET /meta, display deployment and service kind, and let the Commander save the URL. Explicit URL overrides are temporary. Reject a wrong service or unsupported major before enabling operations. Verify TLS with host trust, including the local cluster CA. All service requests go directly over HTTPS without login or auth headers. SSH host checks belong to Hangar's backend.

Show the connected deployment in the header and the complete endpoint in Connection. Connection settings (URL/profile/theme/mouse/motion) live on the client. Config edits change the explicitly selected remote service or node. Switching endpoint clears target-bound caches, cancels pending reads and asks how to handle a dirty remote form. Connection loss retains the last timestamped view. Offer reconnect with backoff and manual retry. Resolve an unacknowledged write against its original target and idempotency key.

## Screen and controls

Use the alternate screen, a one-line service/connection header, foldable navigation, primary list, optional detail pane and one-line action footer. At 120 columns and above, show list and inspector side by side. At 80–119 use one main pane with a navigation drawer. Below 80, prioritize title/status and current selection, with details full-screen. A resize keeps filters, draft, selected ID and scroll anchor. Restore cursor, mouse reporting, paste and raw mode on exit, interrupt, handled failure and suspend. Reacquire and repaint on resume. On noninteractive stdin/stdout return a plain diagnostic without changing terminal modes. Help and version work without a TTY.

| Intent | Keyboard outside text entry | Mouse |
| --- | --- | --- |
| Navigate and focus | Tab / Shift-Tab cycle visible panes or controls. Arrows or j/k move. Enter opens selection. | Click sidebar or row to focus/open. Wheel scrolls the pane under the pointer. |
| Navigate back | Esc closes the topmost dialog, drawer or detail. | Click Back/Close or a navigation entry. |
| Filter and choose actions | / opens filters, Ctrl-P opens the action palette, ? shows contextual keys. | Click Filters, action menu or Help in the footer. |
| Page or refresh | Page Up/Down, Home/End, r to refresh the current view. | Click paging controls or Refresh. |
| Apply or cancel edits | Tab through fields and actions, Enter activates focused button, Esc reviews a dirty draft. | Click field, Apply/Discard and the same confirmation actions. |
| Quit | q at a view, or Ctrl-C, offers to resolve a dirty form or active transfer. | Choose Quit in the action menu. |

Text fields consume printable keys and paste literally. Escape returns focus to the invoking control. Both input paths dispatch the same action, capability and revision checks. Confirm removal against the resource ID captured when opening the dialog. Mouse activation requires matching press/release on a still-visible stable target. Support terminal/tmux mouse forwarding where enabled, plus `--no-mouse` for native selection. Keyboard alone reaches every workflow.

Use the six [web theme families and variants](../FE_SPECS/INDEX.md) with truecolor, 256/16-color approximations and a monochrome fallback using outlines, markers and labels. One pending operation can use a small pulse or spinner. Reduced motion uses a stationary glyph. Render all remote text as inert cell content, including filenames, transcripts and error strings. Strip terminal control sequences and handle wide or combining characters during clipping and hit testing.

## Responsiveness targets for acceptance

Redraw on dirty state, input or resize. Coalesce simultaneous updates and cap animation at 30 frames/s. Once an unchanged page settles, it should issue zero animation redraws in a 30-second idle trace with motion off. Bound list/history caches and evict distant pages. Cancel superseded reads, discard out-of-order responses and stream downloads with bounded buffers. A slow service should never delay local navigation. Test an 80×24 tmux pane and a 160×48 terminal with 10,000 server-side records, pages of at most 100, and 500 ms simulated API latency. Target p95 local input-to-paint below 50 ms, measured separately from network time.
