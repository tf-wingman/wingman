import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError, CopyValue, ErrorNotice, useConnection } from "@wingman/ui";
import { Observed } from "./directory";
import { words } from "./models";
import type { Entry, EntryWindow } from "./conversation-model";
import "./conversation.css";

function TranscriptEntry({
  entry,
  anchored,
}: {
  entry: Entry;
  anchored: boolean;
}) {
  const { meta } = useConnection();
  const formation = meta?.public_web_bases.formation;
  const files = meta?.public_web_bases.file_store;
  const task = entry.task_ref;
  return (
    <article
      id={`entry-${entry.sequence}`}
      className={`transcript-entry ${anchored ? "is-anchor" : ""}`}
      aria-label={`Entry ${entry.sequence}`}
    >
      <header>
        <h2>
          Entry {entry.sequence} · {words(entry.kind)}
        </h2>
        <span>
          {entry.actor_label || entry.actor.id || words(entry.actor.kind)}
        </span>
        <Observed at={entry.at} />
      </header>
      <div className="stored-text">{entry.text}</div>
      <footer>
        {entry.delivery_state && (
          <span>Delivery: {words(entry.delivery_state)}</span>
        )}
        {entry.dm && (
          <span>
            {words(entry.dm.platform)} · {entry.dm.direction} · Account{" "}
            {entry.dm.external_account_id} ·{" "}
            {entry.dm.is_dm === false ? "Channel" : "DM"} {entry.dm.dm_id}
            {entry.dm.topic_id && ` · Topic ${entry.dm.topic_id}`}
            {entry.dm.delivery_outcome?.error_code &&
              ` · ${entry.dm.delivery_outcome.error_code}`}
          </span>
        )}
        {task && (
          <div>
            {formation ? (
              <a
                href={`${formation.replace(/\/$/, "")}/tasks/${task.task_id}${task.entry_id ? `?entry=${encodeURIComponent(task.entry_id)}` : ""}`}
              >
                Task {task.task_id}
              </a>
            ) : (
              <span>Task {task.task_id}</span>
            )}
            {task.entry_id && (
              <span className="subline mono">Task entry {task.entry_id}</span>
            )}
          </div>
        )}
        {entry.attachments.map((file, index) => (
          <div className="transcript-file" key={`${entry.id}/${index}`}>
            {files ? (
              <a
                href={`${files.replace(/\/$/, "")}/files/${file.hash}?filename=${encodeURIComponent(file.filename)}`}
              >
                {file.filename}
              </a>
            ) : (
              <span>{file.filename}</span>
            )}
            <CopyValue value={file.hash} />
          </div>
        ))}
        <span className="mono">{entry.id}</span>
      </footer>
    </article>
  );
}

export function TranscriptPage() {
  const { id } = useParams();
  return <Transcript key={id} id={id!} />;
}

function Transcript({ id }: { id: string }) {
  const [search, setSearch] = useSearchParams();
  const { api } = useConnection();
  const [generation, setGeneration] = useState(0);
  const didAnchor = useRef<string | null>(null);
  const query = new URLSearchParams({ limit: "50" });
  const cursor = search.get("window");
  const anchor = search.get("entry");
  if (cursor) query.set("cursor", cursor);
  else if (anchor && !search.get("latest")) {
    query.set(/^[1-9]\d*$/.test(anchor) ? "around" : "around_entry_id", anchor);
  }
  const path = `conversations/${id}/entries?${query}`;
  const transcript = useQuery({
    queryKey: [api.base, path, generation],
    queryFn: ({ signal }) => api.get<EntryWindow>(path, signal),
  });
  const head = useQuery({
    queryKey: [api.base, `conversations/${id}/entries?limit=1`, "head"],
    queryFn: ({ signal }) =>
      api.get<EntryWindow>(`conversations/${id}/entries?limit=1`, signal),
    refetchInterval: 10000,
  });
  const headSequence = head.data
    ? head.data.items.at(-1)?.sequence || 0
    : undefined;
  useEffect(() => {
    if (!transcript.data || !anchor || cursor || search.get("latest")) return;
    const identity = `${id}/${anchor}/${generation}`;
    if (didAnchor.current !== identity) {
      const entry = transcript.data.items.find(
        (value) => String(value.sequence) === anchor || value.id === anchor,
      );
      document
        .getElementById(`entry-${entry?.sequence}`)
        ?.scrollIntoView({ block: "center" });
      didAnchor.current = identity;
    }
  }, [transcript.data, anchor, cursor, search, id, generation]);

  const back = new URLSearchParams(search);
  back.delete("window");
  back.delete("latest");
  function move(window: string) {
    const next = new URLSearchParams(search);
    next.set("window", window);
    setSearch(next);
  }
  async function retry() {
    if (
      transcript.error instanceof ApiError &&
      transcript.error.status === 410
    ) {
      const next = new URLSearchParams(search);
      next.delete("window");
      setSearch(next);
      setGeneration((value) => value + 1);
    } else await transcript.refetch();
  }
  return (
    <div className="page transcript">
      <Link to={`/conversations?${back}`}>Back to results</Link>
      <div className="page-heading">
        <h1>Conversation</h1>
        <button
          onClick={() => transcript.refetch()}
          disabled={transcript.isFetching}
        >
          Refresh page
        </button>
      </div>
      <CopyValue value={id} />
      <ErrorNotice
        error={transcript.error}
        retry={retry}
        observedAt={transcript.dataUpdatedAt}
      />
      <ErrorNotice error={head.error} retry={() => head.refetch()} />
      <div className="transcript-incoming" aria-live="polite">
        {headSequence !== undefined && (
          <Incoming
            initial={headSequence}
            latest={headSequence}
            open={() => {
              const next = new URLSearchParams(search);
              next.delete("window");
              next.set("latest", "1");
              setSearch(next);
              setGeneration((value) => value + 1);
            }}
          />
        )}
      </div>
      {!transcript.data ? (
        transcript.isLoading && (
          <div className="skeleton" aria-label="Loading transcript" />
        )
      ) : (
        <>
          <div className="pagination">
            <span>
              Snapshot · <Observed at={transcript.data.as_of} />
            </span>
            <div className="buttons">
              {transcript.data.previous_cursor && (
                <button onClick={() => move(transcript.data!.previous_cursor!)}>
                  Older entries
                </button>
              )}
              {transcript.data.next_cursor && (
                <button onClick={() => move(transcript.data!.next_cursor!)}>
                  Newer entries
                </button>
              )}
            </div>
          </div>
          {!transcript.data.items.length && (
            <div className="empty">No entries in this window.</div>
          )}
          {transcript.data.items.map((entry) => (
            <TranscriptEntry
              key={entry.id}
              entry={entry}
              anchored={
                String(entry.sequence) === anchor || entry.id === anchor
              }
            />
          ))}
          <div className="pagination">
            <span>{transcript.data.items.length} entries on this page</span>
            <div className="buttons">
              {transcript.data.previous_cursor && (
                <button onClick={() => move(transcript.data!.previous_cursor!)}>
                  Older entries
                </button>
              )}
              {transcript.data.next_cursor && (
                <button onClick={() => move(transcript.data!.next_cursor!)}>
                  Newer entries
                </button>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function Incoming({
  initial,
  latest,
  open,
}: {
  initial: number;
  latest: number;
  open: () => void;
}) {
  const [seen, setSeen] = useState(initial);
  return latest > seen ? (
    <button
      className="primary"
      onClick={() => {
        setSeen(latest);
        open();
      }}
    >
      New entries ({latest - seen})
    </button>
  ) : null;
}
