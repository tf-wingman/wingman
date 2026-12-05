# Hangar API payloads

## Task input over the Formation connection

Each request carries a stable `dispatch_id`, the operation (start a turn or
update an active turn), Task ID, Agent Instance ID, source entry ID, and the
existing Task or appendage payload. For an update, include the target turn’s
start dispatch ID. These identifiers are routing metadata outside the payload.

Hangar’s acknowledgement carries the same `dispatch_id` and its recorded
delivery state. The acknowledgement and recovery rules are defined in
[Dispatch retries](CODEBASE.md#dispatch-retries).
