import { useState } from "react";
import { ErrorNotice } from "@wingman/ui";
import { useChoices } from "./catalog-model";
import { conversationFilters, entryKinds } from "./conversation-model";
import {
  nodeName,
  words,
  type NodeRecord,
  type InstanceRecord,
} from "./models";

export function ConversationFilters({
  initial,
  apply,
}: {
  initial: URLSearchParams;
  apply: (value: URLSearchParams) => void;
}) {
  const [draft, setDraft] = useState(() =>
    Object.fromEntries(
      conversationFilters.map((key) => [key, initial.get(key) || ""]),
    ),
  );
  const nodes = useChoices<NodeRecord>("nodes");
  const agents = useChoices<InstanceRecord>("instances");
  const set = (key: string, value: string) =>
    setDraft({ ...draft, [key]: value });
  return (
    <form
      className="filters conversation-filters"
      onSubmit={(event) => {
        event.preventDefault();
        const next = new URLSearchParams();
        for (const [key, value] of Object.entries(draft))
          if (value.trim()) next.set(key, value.trim());
        apply(next);
      }}
    >
      <label className="search">
        Search stored entries
        <input
          type="search"
          maxLength={2000}
          value={draft.q}
          onChange={(event) => set("q", event.target.value)}
        />
      </label>
      <label>
        Agent
        <select
          value={draft.agent_id}
          onChange={(event) => set("agent_id", event.target.value)}
        >
          <option value="">All agents</option>
          {draft.agent_id &&
            !agents.items.some((agent) => agent.id === draft.agent_id) && (
              <option value={draft.agent_id}>{draft.agent_id}</option>
            )}
          {agents.items.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {agent.label}
              {agent.status === "ended" ? " (ended)" : ""}
            </option>
          ))}
        </select>
      </label>
      <label>
        Node
        <select
          value={draft.node_id}
          onChange={(event) => set("node_id", event.target.value)}
        >
          <option value="">All nodes</option>
          {draft.node_id &&
            !nodes.items.some((node) => node.id === draft.node_id) && (
              <option value={draft.node_id}>{draft.node_id}</option>
            )}
          {nodes.items.map((node) => (
            <option key={node.id} value={node.id}>
              {nodeName(node)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Platform
        <select
          value={draft.platform}
          onChange={(event) => set("platform", event.target.value)}
        >
          <option value="">All platforms</option>
          <option value="telegram">Telegram</option>
          <option value="discord">Discord</option>
        </select>
      </label>
      <label>
        Entry kind
        <select
          value={draft.kind}
          onChange={(event) => set("kind", event.target.value)}
        >
          <option value="">All kinds</option>
          {entryKinds.map((kind) => (
            <option key={kind} value={kind}>
              {words(kind)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Task ID
        <input
          value={draft.task_id}
          onChange={(event) => set("task_id", event.target.value)}
        />
      </label>
      <label>
        From (UTC)
        <input
          type="datetime-local"
          value={draft.from.slice(0, 16)}
          onChange={(event) =>
            set("from", event.target.value ? `${event.target.value}:00Z` : "")
          }
        />
      </label>
      <label>
        Until (UTC)
        <input
          type="datetime-local"
          value={draft.until.slice(0, 16)}
          onChange={(event) =>
            set("until", event.target.value ? `${event.target.value}:00Z` : "")
          }
        />
      </label>
      <button type="submit">Search</button>
      <button
        type="button"
        onClick={() => {
          setDraft(
            Object.fromEntries(conversationFilters.map((key) => [key, ""])),
          );
          apply(new URLSearchParams());
        }}
      >
        Clear
      </button>
      <ErrorNotice error={agents.error} retry={() => agents.refetch()} />
      <ErrorNotice error={nodes.error} retry={() => nodes.refetch()} />
      {agents.hasNextPage && (
        <button
          type="button"
          disabled={agents.isFetchingNextPage}
          onClick={() => agents.fetchNextPage()}
        >
          More agent choices
        </button>
      )}
      {nodes.hasNextPage && (
        <button
          type="button"
          disabled={nodes.isFetchingNextPage}
          onClick={() => nodes.fetchNextPage()}
        >
          More node choices
        </button>
      )}
    </form>
  );
}
