# Hangar API payloads

## Instance directory

`GET /instances` accepts `lifecycle=open` or `lifecycle=ended` along with the other
instance filters. Open instances include idle, provisioning and unreachable instances.
The lifecycle filter is part of the snapshot scope and travels with each page request.

## Task input over the Formation connection

Each request carries a stable `dispatch_id`, the operation (start a turn or
update an active turn), Task ID, Agent Instance ID, source entry ID, and the
existing Task or appendage payload. For an update, include the target turn’s
start dispatch ID. These identifiers are routing metadata outside the payload.

For a Tester or Fixer turn start, the dispatch also carries the recipient role,
the frozen scope revision and its contents, and the Task history entries
required by the [handoff contract](FORMATION_TASK.md#tester-and-fixer-handoffs).
This context accompanies the triggering appendage. Its payload retains the
two fields `comment` and `attachments`. A resend with the same dispatch ID
uses the same revision, entries, and file references.

Hangar’s acknowledgement carries the same `dispatch_id` and its recorded
delivery state. The acknowledgement and recovery rules are defined in
[Dispatch retries](CODEBASE.md#dispatch-retries).
