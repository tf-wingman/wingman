# Formation webapp

Open the board across all projects. Selecting a project narrows the same board. Selecting a card opens an addressable Task. Projects, Tasks and reports are read-only. Preserve Formation's serial roles, handoffs and terminal outcomes. [Task lifecycle](../SPECS/FORMATION_TASK_LIFECYCLE.md)

| Route | Work surface |
| --- | --- |
| `/projects` | Searchable project list with Project Manager, workspace and current Task count. Select a project for its details and filtered board. |
| `/board` | Filter bar above a horizontally scrollable Kanban board. Each card shows title, project, exact status, active role and agent when present, and last change. Narrow screens get one lane at a time with lane names and counts. |
| `/tasks/:id` | Task identity, original payload and attachments, current status, immutable role assignments, related/successor Tasks, then ordered history. A revision selector opens the state at a specific entry. |
| `/reports` | Daily completion bars, median elapsed time to Done, and a distribution of current status. Selecting a bar or segment opens the matching filtered Tasks. Every chart has an accessible table and a measured empty state. |

## Board

| Lane | Exact statuses |
| --- | --- |
| Queue | Created |
| Work | In Progress |
| Review | Submitted, Testing |
| Rework | Findings Submitted, Fixing, Fix Submitted |
| On hold | Paused, Stopped by User |
| Closed | Done, Failed, Blocked, Cancelled |

Each Task appears once under its current status. The card retains the exact status label even when lanes are collapsed. Paused and Stopped by User show the saved phase when known. Blocked is terminal. Expose lane totals independently of loaded cards, page within each lane, and retain selection when a new snapshot moves a card. Cards open on click or Enter. They have no drag, create, reassign or transition controls.

Filters cover all projects or one project, participant agent in any immutable role, optional role, participant's node, exact status and updated range. When combined, agent, role and node must match the same assignment. Resolve node against the assignment's recorded host. Display “Unknown node” when history lacks that fact. Keep closed Tasks and retired agent identities discoverable.

## Task inspection

Attribute each entry to the recorded author and role, preserving order even when an agent held both Tester and Fixer. Present payload and appendages with their original filenames and hashes. Show corrections alongside their superseded entries, submissions with the check that evaluated them, and separate stop request and confirmation times. Let the user follow a linked Conversation entry or File Store object when that webapp is configured. A failed external link leaves the full local Task readable. [Task history](../SPECS/FORMATION_TASK.md)

## Reports, Config and Commander

Default report window is the last seven UTC calendar days including today. Show exact dates. Daily throughput counts distinct Tasks first reaching Done in each bucket. For that same Done cohort measure elapsed wall time from creation to Done, including pauses. An empty cohort has no median. Current status counts use the snapshot time and participant/project filters independently of the completion window. A drill-down carries the appropriate Done time range or current status.

Config exposes Formation settings such as dispatch concurrency through the [common Config workflow](INDEX.md). Commander shows current projects, currently working Tasks (In Progress, Testing, Fixing), and Tasks reaching Done in seven days. The daily strip uses the same Done buckets as Reports.
