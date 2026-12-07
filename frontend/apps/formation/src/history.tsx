import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  CopyValue,
  ErrorNotice,
  useConnection,
  type Api,
  type Page,
} from "@wingman/ui";
import type { HistoryEntry, Task } from "./models";
import { label, words } from "./models";
import { Observed, useDirectory } from "./common";
import { Attachments } from "./attachments";

function author(entry: HistoryEntry, task: Task) {
  if (entry.actor.kind !== "agent")
    return entry.actor.kind === "commander" ? "Commander" : "Formation";
  const assignment = Object.values(task.roles).find(
    (value) => value?.agent.id === entry.actor.id,
  );
  return label(assignment?.agent, entry.actor.id || "Unknown agent");
}

function EntryBody({ entry, task }: { entry: HistoryEntry; task: Task }) {
  const { meta } = useConnection();
  const payload = entry.payload;
  return (
    <>
      <p className="entry-attribution">
        {author(entry, task)}
        {entry.role && ` · ${words(entry.role)}`} · <Observed at={entry.at} />
      </p>
      {entry.actor.id && (
        <details className="entry-identity">
          <summary>Author ID</summary>
          <CopyValue value={entry.actor.id} />
        </details>
      )}
      {"title" in payload && <h4>{payload.title}</h4>}
      <p className="task-text">
        {"description" in payload ? payload.description : payload.comment}
      </p>
      <Attachments items={payload.attachments} />
      {entry.amendment && (
        <div className="scope-amendment">
          <h4>Scope amendment</h4>
          {entry.amendment.title && <p>{entry.amendment.title}</p>}
          {entry.amendment.description && (
            <p className="task-text">{entry.amendment.description}</p>
          )}
          {entry.amendment.attachments && (
            <Attachments items={entry.amendment.attachments} />
          )}
        </div>
      )}
      {entry.conversation_ref && (
        <div className="entry-conversation">
          {meta?.public_web_bases.hangar ? (
            <a
              target="_blank"
              rel="noreferrer"
              href={`${meta.public_web_bases.hangar.replace(/\/$/, "")}/conversations/${entry.conversation_ref.conversation_id}?entry=${encodeURIComponent(entry.conversation_ref.entry_id)}`}
            >
              Open Conversation entry
            </a>
          ) : (
            <span>Conversation entry</span>
          )}
          <CopyValue value={entry.conversation_ref.conversation_id} />
          <CopyValue value={entry.conversation_ref.entry_id} />
        </div>
      )}
    </>
  );
}

async function findEntry(
  api: Api,
  task: Task,
  matches: (entry: HistoryEntry) => boolean,
  signal: AbortSignal,
) {
  let cursor: string | null = null;
  // The API exposes immutable history pages. Scan only on an explicit reference
  // request, keeping one page in memory and cancelling when the view is left.
  for (let count = 0; count < task.sequence; count++) {
    const query = new URLSearchParams({
      sequence: String(task.sequence),
      limit: "100",
    });
    if (cursor) query.set("cursor", cursor);
    const page: Page<HistoryEntry> = await api.get(
      `tasks/${task.id}/history?${query}`,
      signal,
    );
    const found = page.items.find(matches);
    if (found) return found;
    if (!page.next_cursor || page.next_cursor === cursor) break;
    cursor = page.next_cursor;
  }
  return null;
}

function Reference({
  task,
  source,
  name,
  known,
  initiallyOpen = false,
  evaluation = false,
}: {
  task: Task;
  source: string;
  name: string;
  known: HistoryEntry | undefined;
  initiallyOpen?: boolean;
  evaluation?: boolean;
}) {
  const [open, setOpen] = useState(initiallyOpen);
  const { api } = useConnection();
  const result = useQuery({
    queryKey: [
      api.base,
      "task-entry",
      task.id,
      task.sequence,
      source,
      evaluation,
    ],
    queryFn: async ({ signal }) => {
      if (known) return known;
      const entry = await findEntry(
        api,
        task,
        (value) =>
          evaluation
            ? value.links.evaluated_submission_id === source
            : value.id === source,
        signal,
      );
      if (!entry && !evaluation)
        throw new Error(
          "The referenced entry is unavailable in this Task revision",
        );
      return entry;
    },
    enabled: open,
  });
  const [search] = useSearchParams();
  const entry = result.data;
  useEffect(() => {
    if (initiallyOpen && entry) {
      const element = document.getElementById("linked-task-entry");
      element?.scrollIntoView({ block: "start" });
      element?.focus({ preventScroll: true });
    }
  }, [initiallyOpen, entry]);
  const revision = new URLSearchParams(search);
  revision.delete("cursor");
  revision.delete("entry");
  if (entry) revision.set("sequence", String(entry.sequence));
  return (
    <details
      open={open}
      className="history-reference"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        {name}
        {known ? ` · Entry ${known.sequence}` : !evaluation && ` · ${source}`}
      </summary>
      {(!evaluation || entry) && <CopyValue value={entry?.id || source} />}
      {evaluation && result.data === null && (
        <p>No evaluation in this revision.</p>
      )}
      <ErrorNotice error={result.error} retry={() => result.refetch()} />
      {result.isLoading && <p>Finding referenced entry…</p>}
      {entry && (
        <div className="referenced-entry">
          <h4>
            Entry {entry.sequence} · {words(entry.kind)}
          </h4>
          <EntryBody entry={entry} task={task} />
          <Link to={`/tasks/${task.id}?${revision}`}>
            View revision {entry.sequence}
          </Link>
        </div>
      )}
    </details>
  );
}

const linkNames: Record<string, string> = {
  evaluated_submission_id: "Evaluated submission",
  findings_entry_id: "Findings addressed",
  supersedes_entry_id: "Supersedes",
  question_entry_id: "Answers question",
  frozen_scope_entry_id: "Frozen scope",
};

export function TaskHistory({ task }: { task: Task }) {
  const [search] = useSearchParams();
  const { result, retry, controls } = useDirectory<HistoryEntry>(
    `tasks/${task.id}/history`,
    [],
    { sequence: String(task.sequence) },
  );
  const entries = result.data?.items || [];
  return (
    <section className="task-history" aria-label="Task history">
      <div className="page-heading">
        <h2>History</h2>
        <span className="muted">Through entry {task.sequence}</span>
      </div>
      {search.get("entry") && (
        <div id="linked-task-entry" tabIndex={-1}>
          <Reference
            key={search.get("entry")}
            task={task}
            source={search.get("entry")!}
            name="Linked history entry"
            known={entries.find((value) => value.id === search.get("entry"))}
            initiallyOpen
          />
        </div>
      )}
      <ErrorNotice
        error={result.error}
        retry={retry}
        observedAt={result.dataUpdatedAt}
      />
      {!result.data && result.isLoading && (
        <div className="skeleton" aria-label="Loading history" />
      )}
      <ol className="history-entries" start={entries[0]?.sequence || 1}>
        {entries.map((entry) => (
          <li key={entry.id} id={`entry-${entry.id}`} data-entry-id={entry.id}>
            <div className="entry-heading">
              <h3>
                Entry {entry.sequence} · {words(entry.kind)}
              </h3>
              <span className={`status status-${entry.to_status}`}>
                {entry.from_status && entry.from_status !== entry.to_status
                  ? `${words(entry.from_status)} → `
                  : ""}
                {words(entry.to_status)}
              </span>
            </div>
            <EntryBody entry={entry} task={task} />
            {Object.entries(entry.links).map(([name, source]) => (
              <Reference
                key={`${name}:${source}`}
                task={task}
                source={source}
                name={linkNames[name] || words(name)}
                known={entries.find((value) => value.id === source)}
              />
            ))}
            {(entry.kind === "submitted" || entry.kind === "fix_submitted") && (
              <Reference
                task={task}
                evaluation
                name="Evaluation"
                source={entry.id}
                known={entries.find(
                  (value) => value.links.evaluated_submission_id === entry.id,
                )}
              />
            )}
          </li>
        ))}
      </ol>
      {controls}
    </section>
  );
}
