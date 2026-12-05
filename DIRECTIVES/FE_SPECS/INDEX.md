# Webapps for the Commander

Each service ships one TypeScript + React webapp with its own entry point, build, public base URL and runtime API base URL. Point a browser at the service's web URL to enter its landing view. A static host on another node can serve the bundle. Route fallbacks support direct links and reloads under a deployment path prefix. Prefer a same-origin API proxy. For separate origins, the service explicitly allows its configured web origin. Use HTTPS with the cluster's trusted certificate chain.

Config displays the full API base URL, including any path prefix. On connection, the webapp reads `GET /meta` at that base and enables service operations only after confirming the expected service kind and a supported API major version. On mismatch, the connection error shows the endpoint and the expected and reported service or version.

| Webapp | Landing view | Primary navigation |
| --- | --- | --- |
| [Hangar](HANGAR.md) | Nodes | Nodes · Instances · Groups · Harnesses · Conversations |
| [File Store](FILE_STORE.md) | Files | Files |
| [Formation](FORMATION.md) | Board | Board · Projects · Reports |

All three include **Config** and **Commander** in the rail footer. They open directly for the sole local user, without login, accounts, roles or FE-to-BE authentication. Shared theme tokens, components and API types may ship inside each build. Each webapp must start, refresh and perform its own work with the other two webapps offline. Discover optional public web links from service metadata. If a destination is unavailable, preserve the local record and offer its copyable reference.

## Layout and interaction

Use a narrow service rail, a single page title and one dominant work surface. On wide screens selecting a row opens a detail pane beside the list. On narrow screens use a detail route with Back returning to the selection, filters and scroll position. Encode active filters, selection and report range in the URL. Display short IDs in dense views and expose the full value on focus or copy. Use tabular numerals for counts, a compact icon plus a word for status, and visible focus indicators. Keep navigation, row selection, form errors, dialogs and dismiss actions keyboard accessible. Move focus into a dialog and restore it when dismissed.

Use labels such as “Clone”, “Last seen” and “Retry”. Put units on axes and counts beside their filters. Reserve explanatory sentences for a failure, a constraint on an action or an irreversible consequence. Cap motion at a brief transition when data changes. Respect reduced motion. Loading uses a stable skeleton. Distinguish an empty collection from zero filter matches (Clear filters). A failed refresh keeps the last successful data with its timestamp and a Retry action. Page large collections on the server.

## Six whole-app themes

| Family | Light | Dark |
| --- | --- | --- |
| Material | Light neutral surfaces, indigo primary | Charcoal tonal surfaces, pale indigo primary |
| Monokai Extended | Paper surfaces, plum and olive accents | Warm near-black surfaces, pink and lime accents |
| Solarized | Ivory base, blue primary, ochre emphasis | Deep teal base, blue primary, ochre emphasis |

Theme every route, overlay, form control, chart, selected row, focus ring, status and preview frame. Preserve the original colors of file content. Verify text contrast (4.5:1 for body text), independent shape or label cues, and a visible selection in all six. First visit follows the system light/dark preference in Material. An explicit choice persists locally per webapp before first paint.

## Config and Commander

At `/config`, show the service and target scope above typed settings grouped by purpose. Distinguish the effective value from a pending edit, units, defaults and any restart requirement. Validate fields inline. Show the changed keys and target before Apply. Discard restores the last fetched values. A version conflict retains the draft while showing the newer server values for review. After Apply, read back the effective and pending state. Secrets appear only as configured/unset indicators. Deployment credentials stay with the operator.

At `/commander`, use a compact call-sign plate headed “Commander”, a service glyph, deployment name and last observation time. Pair one large local metric with a seven-day strip of activity and two smaller measures defined on the service page. Use monospace counters and fine grid lines for the instrument-panel look. Label units, time window and stale or partial coverage. Show an em dash for unavailable measurements and zero only for measured zero. Each instrument opens the associated service view when there is a matching filter. Profile and theme preferences need no identity service.
