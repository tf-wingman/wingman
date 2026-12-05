# wingman-hangar

Start at Nodes with the connected cluster visible. Tab moves between navigation, list and inspector. The [shared controls](INDEX.md) apply to every action. Match the targeting, status and revision rules of [Hangar web](../FE_SPECS/HANGAR.md).

| Surface | Terminal workflow |
| --- | --- |
| Nodes | Scan role, reachability, last seen and count. Open an inspector for identity, endpoint and hosted instances. Add via a short SSH target form → fingerprint and preflight → confirm membership. Remove opens a blocker summary and names the exact Secondary and idle Coordinator affected. Retain draft after failed checks. |
| Instances | Page the cluster registry with node, status, template and group filters. Inspect thread, model, workspace, group and harness revisions. Jump to that instance's Conversation. |
| Groups and Harnesses | Switch catalogs from navigation. Inspect built-in fields and select Clone. Add or edit a custom draft with form controls appropriate to each field, review the difference, then save. Remove only an eligible custom revision. Preserve the draft on a conflicting edit and show the server version. |
| Conversations | Search stored entries and filter by instance, node, platform, Task, kind and dates. Open a hit in context. Move backward and forward by page. An explicit “Latest” action reveals newly arrived entries while preserving a reader's position until invoked. Show literal text, actor, sequence, source, attachment names/hashes and Task references. |
| Config | Select node → edit typed values → review target and changed keys → apply and read back. Show unreachable, stale and restart-pending states. |
| Commander | Display agent and reachable-node counts with a seven-day token sparkline, absolute total and reporting coverage. Enter on a count opens the corresponding list. |

Wide panes can show the transcript next to results. Narrow panes switch between results and transcript with the selected entry retained. Prefer paging and wrapping the current entry to drawing an entire lifetime thread. Long content scrolls within the reader.
