import type { Reference } from "@wingman/ui";

export const conversationFilters = [
  "agent_id",
  "node_id",
  "task_id",
  "platform",
  "kind",
  "from",
  "until",
  "q",
];
export const entryKinds = [
  "input",
  "result",
  "question",
  "answer",
  "timeout",
  "safety_error",
  "error",
];
export type Conversation = {
  id: string;
  agent: Reference;
  node: Reference;
  latest_at: string | null;
  latest_sequence: number;
  matching_anchors: { entry_id: string; sequence: number }[];
};
export type Entry = {
  id: string;
  sequence: number;
  kind: string;
  at: string;
  actor: { kind: string; id: string | null };
  actor_label: string | null;
  text: string;
  attachments: { hash: string; filename: string }[];
  source_message_id: string | null;
  dispatch_id: string | null;
  task_ref: { task_id: string; entry_id: string | null } | null;
  dm: {
    platform: string;
    direction: string;
    dm_id: string;
    is_dm?: boolean;
    topic_id?: number | null;
    external_account_id: string;
    delivery_outcome?: { state: string; error_code?: string };
  } | null;
  delivery_state: string | null;
};
export type EntryWindow = {
  items: Entry[];
  previous_cursor: string | null;
  next_cursor: string | null;
  as_of: string;
  snapshot: string;
};
