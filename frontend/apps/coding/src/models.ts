import type { Reference } from "@wingman/ui";

export type Instance = {
  id: string;
  label: string;
  node: Reference;
  group: Reference;
  template?: Reference;
  base_group: string;
  workspace: string;
  project_id: string | null;
  connector: string;
  model: string;
  effort: string;
  status: string;
  waiting_for_decision?: boolean;
  reachability: string;
  conversation_id: string | null;
  ended_at: string | null;
};

export type Attachment = { filename: string; hash: string };

export type TurnReceipt = {
  request_id: string;
  instance_id: string;
  conversation_id: string;
  input_entry_id: string;
  output_entry_id: string | null;
  state: string;
  error_code: string | null;
  stop_reason?: string | null;
  created_at: string;
  project_launch?: {
    project_id: string;
    name: string;
    request_id: string | null;
    delegation_state: string | null;
    delegation_error: string | null;
  } | null;
};

export type Decision = {
  id: string;
  request_id: string;
  question_entry_id: string;
  prompt: {
    title: string;
    detail: string;
    choices: { id: string; label: string }[];
    allow_text: boolean;
  };
  choice: string | null;
  answer_entry_id: string | null;
  closed: boolean;
};

export type CodingState = {
  actions: string[];
  turn: TurnReceipt | null;
  task_id: string | null;
  requests?: Decision[];
};

export type WorkSummary = {
  request_id: string;
  files_changed: number;
  file_operations: number;
  commands: number;
  failed: number;
  omitted: number;
  current: string | null;
  paths?: string[];
};

export type WorkReport = {
  request_id: string;
  items: {
    id: string;
    kind: "files" | "command";
    state: string;
    files: { path: string; change: string | null; diff: string | null }[];
    omitted_files: number;
    command: string | null;
    exit_code: number | null;
    output: string | null;
  }[];
};

export type CodingSnapshot = CodingState & { text: string; work?: WorkSummary };

export type ControlReceipt = {
  instance_id: string;
  request_id: string;
  action: "interrupt" | "steer";
  state:
    "requested" | "delivered" | "target_finished" | "unsupported" | "uncertain";
  input_entry_id: string | null;
};

export type Entry = {
  id: string;
  sequence: number;
  kind: string;
  at: string;
  actor: { kind: string; id: string | null };
  actor_label: string | null;
  text: string;
  commander_text?: string | null;
  source_text?: string | null;
  work?: WorkSummary | null;
  attachments: Attachment[];
  task_ref: { task_id: string; entry_id: string | null } | null;
  delivery_state: string | null;
};

export type EntryWindow = {
  items: Entry[];
  previous_cursor: string | null;
  next_cursor: string | null;
};

export function words(value: string) {
  return value
    .replaceAll("_", " ")
    .replace(/^./, (initial) => initial.toUpperCase());
}

export function provider(connector: string) {
  switch (connector) {
    case "opencode":
      return "OpenCode";
    case "codex":
      return "Codex";
    case "claude_code":
      return "Claude Code";
    default:
      return words(connector);
  }
}
