# Wingman design notes

## Proposed Formation skill for Drones

Consider one shared Formation skill for every Drone template. The Task would
identify each deliverable and its destination, such as the project workspace,
Project Library, Shared Library, or the Task itself. The template supplies
domain expertise. The skill would teach the Drone how to submit the requested
change, inspect a revision, or respond to a conflict.

### Who calls Formation?

The Task spec describes agents calling Formation directly. The delivery spec
describes Hangar submitting results on an agent’s behalf. One option is to
give Drones named actions and let Hangar call Formation with the acting
Drone’s identity. Hangar would handle credentials and retries. Formation
would own library membership, revision checks, and publication. The API
contract is still open. [Task](../SPECS/FORMATION_TASK.md) ·
[Task delivery](../SPECS/CODEBASE.md#task-delivery)

### Scenarios to work through

1. **Create a project report.** An Accountant submits a reconciliation report
   to a tested Task. Can the Tester inspect the exact proposed revision, and
   does marking the Task Done publish that revision in the Project Library?
2. **Edit a shared checklist.** A Legal Reviewer reads a Shared Library
   document and proposes an edit. What happens if another Drone publishes a
   revision before the edit is accepted?
3. **Remove a document.** A QA Drone reviews a proposed removal and its
   rationale. When does the document leave the index, and how do earlier
   Tasks continue to resolve the revisions they cited?

Start with the tested report. Trace what the Assignee submits, what the
Tester reviews, who publishes the accepted revision, and what Done
guarantees. Draft the skill once that workflow works end to end, using the
operations the API actually supports.
