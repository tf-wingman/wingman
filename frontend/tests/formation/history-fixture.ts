import type {
  HistoryEntry,
  Status,
  Task,
} from "../../apps/formation/src/models";

export function seedHistory(
  task: Task,
  index: number,
  uuid: (index: number) => string,
  observed: string,
) {
  const entries: HistoryEntry[] = [];
  const target = task.status;
  let submission = "",
    findings = "";
  function append(
    kind: string,
    status: Status,
    comment: string,
    role: HistoryEntry["role"] = null,
    links: Record<string, string> = {},
    attachments: { hash: string; filename: string }[] = [],
  ) {
    const sequence = entries.length + 1;
    const entry: HistoryEntry = {
      id: uuid(800_000 + index * 1000 + sequence),
      sequence,
      at: new Date(
        Date.parse(observed) - 3_600_000 + sequence * 1000,
      ).toISOString(),
      actor:
        kind === "started"
          ? { kind: "system", id: null }
          : {
              kind: "agent",
              id: (role ? task.roles[role]! : task.roles.creator!).agent.id,
            },
      role,
      kind,
      payload:
        kind === "created"
          ? structuredClone(task.original_payload)
          : { comment, attachments },
      from_status: entries.at(-1)?.to_status || null,
      to_status: status,
      links,
      conversation_ref: null,
    };
    if (kind === "findings_submitted" || kind === "done")
      entry.links.evaluated_submission_id = submission;
    if (kind === "fix_submitted") entry.links.findings_entry_id = findings;
    if (kind === "submitted" || kind === "fix_submitted") submission = entry.id;
    if (kind === "findings_submitted") findings = entry.id;
    entries.push(entry);
    return entry;
  }
  append("created", "created", "");
  if (target !== "created")
    append("started", "in_progress", "Initial work started", "assignee");
  if (target === "failed")
    append(
      "failed",
      "failed",
      "The source ledger is irrecoverable.",
      "assignee",
    );
  else if (target === "blocked")
    append(
      "provider_safety_stop",
      "blocked",
      "Provider safety setting stopped the turn.",
      "assignee",
    );
  else if (!["created", "in_progress"].includes(target)) {
    if (target === "done" && index >= 13) {
      append(
        "paused",
        "paused",
        "Waiting for the confirmed tax rate.",
        "assignee",
      );
      append("resumed", "paused", "Tax rate confirmed.", "assignee");
      append(
        "started",
        "in_progress",
        "Continuing after clarification",
        "assignee",
      );
    }
    if (target === "done") {
      task.original_payload.attachments = [
        { hash: "d".repeat(64), filename: "Original ledger.csv" },
      ];
      entries[0].payload = structuredClone(task.original_payload);
      task.effective_payload = {
        ...task.original_payload,
        description: "Reconcile the ledger and include the tax schedule.",
      };
      const amendment = append(
        "scope_amendment",
        "in_progress",
        "Include the tax schedule.",
      );
      amendment.amendment = { description: task.effective_payload.description };
    }
    append(
      "submitted",
      "submitted",
      "Initial reconciliation is ready.",
      "assignee",
      {},
      [{ hash: "a".repeat(64), filename: "Ledger <signed> final.pdf" }],
    );
    if (target !== "submitted")
      append("started", "testing", "Testing the initial submission", "tester");
    if (!["submitted", "testing"].includes(target))
      append(
        "findings_submitted",
        "findings_submitted",
        "First check: rounding differs by one cent.",
        "tester",
      );
    if (!["submitted", "testing", "findings_submitted"].includes(target))
      append("started", "fixing", "Addressing the rounding finding", "fixer");
    if (target === "paused") {
      const pause = append(
        "paused",
        "paused",
        "Which rounding convention should be used?",
        "fixer",
      );
      task.pause = {
        entry_id: pause.id,
        role: "fixer",
        reason: "Which rounding convention should be used?",
        at: pause.at,
      };
    } else if (["stopped_by_user", "cancelled"].includes(target)) {
      const stop = append(
        "stopped",
        "stopped_by_user",
        "Hold this audit until I confirm the input.",
      );
      stop.actor = { kind: "commander", id: null };
      task.stop = {
        id: uuid(900_000 + index),
        entry_id: stop.id,
        state: "confirmed",
        reason: "Hold this audit until I confirm the input.",
        issuer: stop.actor,
        requested_at: stop.at,
        stopped_at: new Date(Date.parse(stop.at) + 500).toISOString(),
        cutoff_at: new Date(Date.parse(stop.at) + 43_200_000).toISOString(),
      };
      if (target === "cancelled")
        append(
          "cancelled",
          "cancelled",
          "Create a successor using the accepted evidence so far.",
        );
    } else if (target === "fix_submitted" || target === "done")
      append(
        "fix_submitted",
        "fix_submitted",
        "First rounding correction.",
        "fixer",
        {},
        [{ hash: "b".repeat(64), filename: "Rounding correction.pdf" }],
      );
    if (target === "done") {
      append("started", "testing", "Retesting the first correction", "tester");
      append(
        "findings_submitted",
        "findings_submitted",
        "Second check: tax subtotal needs adjustment.",
        "tester",
      );
      append("started", "fixing", "Correcting the tax subtotal", "fixer");
      append(
        "fix_submitted",
        "fix_submitted",
        "Tax subtotal corrected.",
        "fixer",
        {},
        [{ hash: "c".repeat(64), filename: "Accepted reconciliation.pdf" }],
      );
      append("started", "testing", "Retesting the final correction", "tester");
      const verdict = append(
        "done",
        "done",
        "Both checks pass. Reconciliation accepted.",
        "tester",
      );
      verdict.conversation_ref = {
        conversation_id: uuid(920_000 + index),
        entry_id: uuid(930_000 + index),
      };
      const mistaken = append("comment", "done", "The accepted amount is 105.");
      append(
        "correction",
        "done",
        "Correction: the accepted amount is 150.",
        null,
        { supersedes_entry_id: mistaken.id },
      );
    }
  }
  if (target === "in_progress")
    for (let n = 0; n < 70; n++)
      append(
        "progress",
        "in_progress",
        `Audit evidence row ${n + 1}`,
        "assignee",
      );
  task.sequence = entries.length;
  if (target === "done") {
    const end = Date.parse(
      index < 13 ? "2026-12-02T09:00:00Z" : "2026-12-03T00:00:00Z",
    );
    const duration = (index < 13 ? 1 : 3) * 3_600_000;
    const verdict = entries.findIndex((entry) => entry.kind === "done");
    for (const [position, entry] of entries.entries())
      entry.at = new Date(
        position <= verdict
          ? end - duration + (duration * position) / verdict
          : end + (position - verdict) * 1000,
      ).toISOString();
  }
  return entries;
}
