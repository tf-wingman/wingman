import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  type Api,
  Dialog,
  ErrorNotice,
  type Page,
  useConnection,
} from "@wingman/ui";
import { isRejected, post, useStoredSubmission } from "./coding-api";
import { type Instance, provider, words } from "./models";

type Node = {
  id: string;
  ssh: { user: string; host: string };
  reachability: string;
  retired_at: string | null;
};
type Definition = { id: string; name: string };
type Compat = Definition & { compatible_template_ids: string[] };
type Group = Compat & { origin: string; base_group: string };
type Harness = Compat & {
  connector: string;
  default_model: string;
  retired_at: string | null;
};
type CreateThread = {
  actor: { kind: "commander" };
  node_id: string;
  label: string;
  group_id: string;
  template_id: string;
  harness_id: string;
  workspace: string;
};

async function list<T>(api: Api, path: string, signal: AbortSignal) {
  const items: T[] = [];
  let cursor: string | null = null;
  do {
    const query = new URLSearchParams({ limit: "100" });
    if (cursor) query.set("cursor", cursor);
    const page: Page<T> = await api.get(`${path}?${query}`, signal);
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}

export function NewThread({
  close,
  opened,
}: {
  close: () => void;
  opened: (id: string) => void;
}) {
  const { api } = useConnection();
  const [submission, saveSubmission] = useStoredSubmission<{
    key: string;
    body: CreateThread;
  }>(`wingman-coding-create:${api.base}`);
  const [label, setLabel] = useState(submission?.body.label ?? "");
  const [workspace, setWorkspace] = useState(submission?.body.workspace ?? "");
  const [node, setNode] = useState(submission?.body.node_id ?? "");
  const [template, setTemplate] = useState(submission?.body.template_id ?? "");
  const [harness, setHarness] = useState(submission?.body.harness_id ?? "");

  const choices = useQuery({
    queryKey: [api.base, "coding-instance-choices"],
    queryFn: async ({ signal }) => {
      const [nodes, groups, templates, harnesses] = await Promise.all([
        list<Node>(api, "nodes", signal),
        list<Group>(api, "groups", signal),
        list<Definition>(api, "templates", signal),
        list<Harness>(api, "harnesses", signal),
      ]);
      const direct = groups.find(
        (group) => group.base_group === "direct" && group.origin === "built_in",
      );
      return {
        nodes: nodes.filter((item) => !item.retired_at),
        group: direct?.id,
        templates: templates.filter((item) =>
          direct?.compatible_template_ids.includes(item.id),
        ),
        harnesses: harnesses.filter((item) => !item.retired_at),
      };
    },
  });
  const create = useMutation({
    mutationFn: ({ key, body }: { key: string; body: CreateThread }) =>
      post<Instance>(api, "instances", key, body),
    onSuccess: ({ data }) => {
      saveSubmission(null);
      opened(data.id);
    },
    onError: (error) => {
      if (isRejected(error)) saveSubmission(null);
    },
  });
  const { group, nodes, templates, harnesses } = choices.data || {};
  const locked = create.isPending || submission !== null;
  const compatible = harnesses?.filter((item) =>
    item.compatible_template_ids.includes(template),
  );
  return (
    <Dialog
      title="New thread"
      close={() => {
        if (!create.isPending) close();
      }}
    >
      <form
        className="coding-new-thread"
        onSubmit={(event) => {
          event.preventDefault();
          if (create.isPending) return;
          if (submission) {
            create.mutate(submission);
          } else {
            if (
              !group ||
              !label.trim() ||
              !workspace.trim() ||
              !node ||
              !template ||
              !harness
            )
              return;
            const request = {
              key: crypto.randomUUID(),
              body: {
                actor: { kind: "commander" as const },
                node_id: node,
                label: label.trim(),
                group_id: group,
                template_id: template,
                harness_id: harness,
                workspace: workspace.trim(),
              },
            };
            saveSubmission(request);
            create.mutate(request);
          }
        }}
      >
        <fieldset disabled={locked}>
          <label>
            Thread name
            <input
              required
              maxLength={200}
              value={label}
              onChange={(event) => setLabel(event.target.value)}
            />
          </label>
          <label>
            Node
            <select
              required
              value={node}
              onChange={(event) => setNode(event.target.value)}
            >
              <option value="">Choose a node</option>
              {nodes?.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.ssh.user}@{item.ssh.host} · {words(item.reachability)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Workspace on node
            <input
              required
              value={workspace}
              onChange={(event) => setWorkspace(event.target.value)}
              placeholder="/srv/work/project"
            />
          </label>
          <label>
            Template
            <select
              required
              value={template}
              onChange={(event) => {
                setTemplate(event.target.value);
                setHarness("");
              }}
            >
              <option value="">Choose a template</option>
              {templates?.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Harness
            <select
              required
              value={harness}
              disabled={!template}
              onChange={(event) => setHarness(event.target.value)}
            >
              <option value="">Choose a harness</option>
              {compatible?.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} · {provider(item.connector)} ·{" "}
                  {item.default_model}
                </option>
              ))}
            </select>
          </label>
        </fieldset>
        {choices.isPending && (
          <p role="status">Loading node and catalog choices…</p>
        )}
        {choices.data && !group && (
          <p role="alert">The Hangar catalog has no Direct Coding group.</p>
        )}
        <ErrorNotice error={choices.error} retry={() => choices.refetch()} />
        {create.error && <p role="alert">{create.error.message}</p>}
        <div className="dialog-actions">
          <button onClick={close} disabled={create.isPending} type="button">
            Close
          </button>
          <button
            className="primary"
            type="submit"
            disabled={create.isPending || (!submission && !group)}
          >
            {create.isPending
              ? "Creating…"
              : submission
                ? "Retry creation"
                : "Create thread"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
