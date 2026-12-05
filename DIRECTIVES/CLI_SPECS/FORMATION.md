# wingman-formation

Start at the all-project board. Use the [Formation web contract](../FE_SPECS/FORMATION.md) for status membership, filters, report arithmetic and read-only behavior. Use the [common terminal shell](INDEX.md) for remote connection, input and themes.

| Surface | Terminal workflow |
| --- | --- |
| Projects | Browse or search project, PM and Task count. Open project details or choose its board. “All projects” clears just the project filter. |
| Board | On wide screens show as many readable lanes as fit, with horizontal lane navigation. On narrow screens show one lane and its total. Left/Right or clicking a lane tab changes lane. Up/Down or wheel browses its cards. Enter/click opens a Task. Filter by project, participant, role, assignment node, exact status and time. |
| Task | Show title, role/agent pairs, exact current status and prior phase, payload and ordered attachments. Page the history by sequence, select a revision and follow submissions, evaluated checks, corrections or linked successors. Keep the inspector anchored as newer entries arrive. |
| Reports | Use bars and numeric counts for daily Done and current status, plus cohort size and median elapsed time. Selecting a bucket opens the board with matching date/status and participant filters. Show the time window and snapshot. |
| Config | Edit the exposed dispatch setting with the shared remote Config form, including stale-revision recovery. |
| Commander | Display project and working Task counts, seven-day Done total and daily activity. Show a labeled zero for measured empty buckets. |

Use one highlighted card and a concise active-role label. Keep all 13 exact lifecycle statuses accessible through the six lanes, including terminal Blocked. A role held twice by the same agent still has two distinct role labels in detail. Presentation adapts chart density and pane count to screen width. Navigation and filters exhaust the available board actions.
