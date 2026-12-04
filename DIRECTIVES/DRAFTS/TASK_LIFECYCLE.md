# Formation task fields and lifecycle

The [Formation spec](../SPECS/WINGMAN.md#formation-task-history) defines
the brief, fixed participant identities, append-only history, and linked
follow-up tasks. The field names, statuses, and acceptance policy below
are proposals for discussion.

## Ten fields at creation

| Purpose | Fields | Use |
| --- | --- | --- |
| Initial assignee brief (3) | `title`, `description`, `attachments` | Put the ask and definition of done in the description. Attachments are an ordered list of Files version references and can be empty. |
| Identification and routing (3) | `task_id`, `project_id`, `created_at` | Formation supplies the task ID and creation time. The project locates the task on its board. |
| Attribution and delivery (3) | `creator_agent_id`, `assignee_agent_id`, `tester_agent_id` | Bind the roles to agent instances at creation. Use null when the task has no tester. |
| Related work (1) | `related_task_ids` | An array of task IDs, initially empty for a standalone task. A successor points back to its predecessor. A link by itself implies no scheduling dependency. |

The board also shows an eleventh field, `status`, derived from the history.
The creator does not supply it. Comments, answers, amendments, submissions,
test evidence, and decisions are entries with an author and an order. The
harness can use the task ID to post a result while keeping routing metadata
out of the assignee's initial brief.

## Six candidate statuses

| Status | When it applies | Allowed next status |
| --- | --- | --- |
| Created | Formation has recorded the task and its participants. | In progress, Failed, Cancelled |
| In progress | The assignee has begun work. | Submitted, Failed, Cancelled |
| Submitted | The assignee has delivered a specific output against a specific brief revision. | Completed, Failed, Cancelled |
| Completed | The output has been accepted against that brief. | Terminal |
| Failed | The work cannot be finished under this assignment, or the submitted result failed acceptance. Record the reason. | Terminal |
| Cancelled | The work was withdrawn before a final decision. Record the reason. | Terminal |

A question, temporary outage, or wait for a specialist can recur. Append the
wait and its resolution to history and show it on the board alongside the
current status. A runtime retry can resume an active task under the same
agent identity. A permanently retired assignee calls for a terminal outcome
and a new linked task if another agent will do the work.

For example, a tester finds that a submitted invoice calculation mishandles
refunds. The tester appends the failing example. A final rejection takes the
task to Failed. A new task links to it and includes that example in its brief.
The original task still identifies exactly what the first assignee delivered.

## Who closes a task without a tester?

One option is for the tester to decide when assigned and for the creator to
accept the evidence otherwise. This gives Completed the same meaning on every
task. Where independent acceptance is required and the creator is also the
assignee, a distinct tester would need to be named at creation. Another
option is to close untested work on explicit submission and distinguish
delivery from verified acceptance wherever downstream work depends on it.

## Who repairs findings during independent testing?

Under this proposal the tester reproduces the defect against
the submitted version and appends evidence. It can attach a failing test or
a suggested diff from a disposable checkout. The assignee decides how to
repair the deliverable or records evidence disputing the finding. The tester
reruns the check against the exact new output version. Two separate Codex
sessions can fill these roles. The choice of model is independent of who
owns the change.

While the task is Submitted, a request for changes and a revised submission
can both be history entries. The status advances only on a final decision.
A final rejection closes the task as Failed. Further repairs then belong to
a linked task. If a check repeats without new evidence or the verification
budget runs out, send the unresolved finding to the project manager.

For a task explicitly defined as finding and fixing defects, give the agent
the assignee role. A tester who discovered a defect can own a linked repair
task. Another agent can independently accept the revision when required.

### Research reviewed on 2026-12-04

- On 20 ProgramBench tasks, zeroshot retained a builder session across
  rounds and gave each checker fresh context. Its comparison supports a
  build/check loop. It did not directly compare which session should edit
  after the same finding. https://zeroshot.sh/blog/review-loop/
- SWE-Review measured improvements from returning a diagnosis to the
  revision agent. Imbue also documented regressions when fixers acted
  beyond the finding. https://arxiv.org/abs/2607.06065
  https://imbue.com/blog/2026-04-29-how-ai-code-review-can-make-correct-code-worse
- Lauren Tan describes separate reproduction and repair automations that
  exchange evidence. Garry Tan's gstack offers both report-only QA and
  test/fix/verify modes. https://x.com/poteto/status/2069824386283319343
  https://github.com/garrytan/gstack/tree/92d64a9e1135afac4ea2e9688a3d074e2de3dec6/qa-only
  https://github.com/garrytan/gstack/tree/92d64a9e1135afac4ea2e9688a3d074e2de3dec6/qa
- Firsthand accounts cover a Codex author repairing
  Claude Code findings, a project stuck in repeated audits, and the use of
  fresh sessions with either one or two model families.
  https://www.reddit.com/r/ClaudeAI/comments/1vv7pdk/
  https://www.reddit.com/r/ClaudeCode/comments/1vissz6/
  https://news.ycombinator.com/item?id=50124506
- The evaluator-optimizer graph routes actionable feedback to the generator
  and accepted work to an exit. Anthropic exercised that pattern with a
  generator and evaluator building applications.
  https://docs.langchain.com/oss/python/langgraph/workflows-agents#evaluator-optimizer
  https://www.anthropic.com/research/harness-design-long-running-apps
