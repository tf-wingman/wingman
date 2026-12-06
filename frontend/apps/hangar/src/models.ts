import type { Page, Reference } from "@wingman/ui";

export type NodeRecord = {
  id: string;
  ssh: { user: string; host: string; port: number };
  role: "main" | "secondary";
  https_base: string;
  reachability: "never_seen" | "reachable" | "stale" | "offline";
  observed_at: string | null;
  instance_count: number;
  membership_revision: number;
  revision: number;
  retired_at: string | null;
  coordinator: Reference | null;
  blockers: { kind: string; id: string; label: string | null }[];
};
export type NodePage = Page<NodeRecord> & {
  membership_revision: number;
  membership_etag: string;
};
export type InstanceRecord = {
  id: string;
  label: string;
  node: Reference;
  group: Reference;
  template: Reference;
  harness: Reference;
  base_group: string;
  bound_revisions: { group: number; template: number; harness: number };
  workspace: string;
  project_id: string | null;
  connector: string;
  thread_ref: string | null;
  model: string;
  effort: string;
  status:
    "provisioning" | "idle" | "running" | "paused" | "uncertain" | "ended";
  revision: number;
  observed_at: string | null;
  reachability: NodeRecord["reachability"];
  conversation_id: string | null;
  ended_at: string | null;
  end_reason: string | null;
};

export function nodeName(node: NodeRecord) {
  return `${node.ssh.user}@${node.ssh.host}`;
}

export function words(value: string) {
  const text = value.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
