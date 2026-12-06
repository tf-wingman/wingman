import type { Reference } from "@wingman/ui";

export type Status =
  | "created"
  | "in_progress"
  | "submitted"
  | "testing"
  | "findings_submitted"
  | "fixing"
  | "fix_submitted"
  | "paused"
  | "done"
  | "failed"
  | "blocked"
  | "stopped_by_user"
  | "cancelled";
export type Role = "creator" | "assignee" | "tester" | "fixer";
export type LaneCode =
  "queue" | "work" | "review" | "rework" | "on_hold" | "closed";
export type TaskCard = {
  id: string;
  title: string;
  project: Reference;
  status: Status;
  active_role: Exclude<Role, "creator"> | null;
  active_agent: Reference | null;
  prior_phase: Status | null;
  last_change_at: string;
};
export type Lane = {
  code: LaneCode;
  label: string;
  total: number;
  items: TaskCard[];
  next_cursor: string | null;
};
export type CodeChoice = { code: string; label: string };
export type Board = {
  as_of: string;
  snapshot: string;
  lanes: Lane[];
  filter_choices: {
    projects: Reference[];
    participants: Reference[];
    nodes: Reference[];
    roles: CodeChoice[];
    statuses: CodeChoice[];
  };
};
export type Project = {
  id: string;
  name: string;
  workspace: string;
  project_manager: Reference;
  task_count: number;
  resources: { kind: string; label: string; reference: string }[];
  library_id: string;
};
export type Attachment = { hash: string; filename: string };
export type Payload = {
  title: string;
  description: string;
  attachments: Attachment[];
};
export type Assignment = { agent: Reference; node: Reference | null };
export type Actor = {
  kind: "commander" | "agent" | "system";
  id: string | null;
};
export type HistoryEntry = {
  id: string;
  sequence: number;
  at: string;
  actor: Actor;
  role: Exclude<Role, "creator"> | null;
  kind: string;
  payload: Payload | { comment: string; attachments: Attachment[] };
  from_status: Status | null;
  to_status: Status;
  links: Record<string, string>;
  conversation_ref: { conversation_id: string; entry_id: string } | null;
  amendment?: Partial<Payload> | null;
};
export type Pause = {
  entry_id: string;
  role: string;
  reason: string;
  at: string;
};
export type Stop = {
  id: string;
  entry_id: string;
  state: string;
  reason: string;
  issuer: Actor;
  requested_at: string;
  stopped_at: string | null;
  cutoff_at: string;
};
export type Task = {
  id: string;
  project: Reference;
  sequence: number;
  original_payload: Payload;
  effective_payload: Payload;
  roles: Record<Role, Assignment | null>;
  status: Status;
  active_role: Exclude<Role, "creator"> | null;
  prior_phase: Status | null;
  pause: Pause | null;
  stop: Stop | null;
  related_task_ids: string[];
  successor_id: string | null;
  dispatch_state: string | null;
};
export type DrillDown = Record<string, string | null>;
export type Report = {
  as_of: string;
  snapshot: string;
  from_date: string;
  until_date: string;
  daily: { date: string; done_count: number; drill_down: DrillDown }[];
  cohort_size: number;
  median_elapsed: { value: number | null; unit: "seconds" };
  status_counts: { status: Status; count: number; drill_down: DrillDown }[];
};
export const filterKeys = [
  "project_id",
  "participant_id",
  "role",
  "node_id",
  "status",
  "updated_from",
  "updated_until",
  "done_from",
  "done_until",
];
export function filtered(search: URLSearchParams, keys = filterKeys) {
  const result = new URLSearchParams();
  for (const key of keys) {
    const value = search.get(key);
    if (value) result.set(key, value);
  }
  return result;
}
export function words(value: string) {
  return value
    .split("_")
    .map((word) => word[0]?.toUpperCase() + word.slice(1))
    .join(" ");
}
export function label(
  value: Reference | null | undefined,
  fallback = "Unknown",
) {
  return value?.label || value?.id || fallback;
}
