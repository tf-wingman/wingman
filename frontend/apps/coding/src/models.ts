import type { Reference } from "@wingman/ui";

export type Instance = {
  id: string;
  label: string;
  node: Reference;
  group: Reference;
  base_group: string;
  workspace: string;
  project_id: string | null;
  connector: string;
  model: string;
  effort: string;
  status: string;
  reachability: string;
  conversation_id: string | null;
};

export type Entry = {
  id: string;
  sequence: number;
  kind: string;
  at: string;
  actor: { kind: string; id: string | null };
  actor_label: string | null;
  text: string;
  attachments: { filename: string; hash: string }[];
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
