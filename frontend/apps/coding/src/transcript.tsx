import { useSearchParams } from "react-router-dom";
import {
  ApiError,
  ErrorNotice,
  useConnection,
  useServiceQuery,
} from "@wingman/ui";
import { type Entry, type EntryWindow, words } from "./models";

function TranscriptEntry({ entry }: { entry: Entry }) {
  const { meta } = useConnection();
  const projectBase = meta?.public_web_bases.formation?.replace(/\/$/, "");
  const filesBase = meta?.public_web_bases.file_store?.replace(/\/$/, "");
  const task = entry.task_ref;
  return (
    <li className="coding-message" id={`entry-${entry.sequence}`}>
      <article>
        <header>
          <strong>{entry.actor_label || words(entry.actor.kind)}</strong>
          <span>{words(entry.kind)}</span>
          <time dateTime={entry.at}>{new Date(entry.at).toLocaleString()}</time>
        </header>
        <div className="coding-message-text">{entry.text}</div>
        {(entry.attachments.length > 0 || task || entry.delivery_state) && (
          <footer>
            {entry.attachments.map((file, index) =>
              filesBase ? (
                <a
                  key={index}
                  href={`${filesBase}/files/${file.hash}?filename=${encodeURIComponent(file.filename)}`}
                  title={file.hash}
                >
                  {file.filename}
                </a>
              ) : (
                <span key={index} title={file.hash}>
                  {file.filename}
                </span>
              ),
            )}
            {task &&
              (projectBase ? (
                <a
                  href={`${projectBase}/tasks/${task.task_id}${task.entry_id ? `?entry=${encodeURIComponent(task.entry_id)}` : ""}`}
                >
                  Task {task.task_id}
                </a>
              ) : (
                <span>Task {task.task_id}</span>
              ))}
            {entry.delivery_state && (
              <span>Delivery {words(entry.delivery_state)}</span>
            )}
          </footer>
        )}
      </article>
    </li>
  );
}

export function Transcript({ id }: { id: string }) {
  const [search, setSearch] = useSearchParams();
  const cursor = search.get("entries");
  const query = new URLSearchParams({ limit: "50" });
  if (cursor) query.set("cursor", cursor);
  const entries = useServiceQuery<EntryWindow>(
    `conversations/${id}/entries?${query}`,
  );

  function selectWindow(value: string | null) {
    const next = new URLSearchParams(search);
    if (value) next.set("entries", value);
    else next.delete("entries");
    setSearch(next);
  }

  return (
    <section
      className="coding-transcript"
      aria-labelledby="coding-conversation-title"
    >
      <header className="coding-transcript-header">
        <h3 id="coding-conversation-title">Conversation</h3>
        <div className="coding-page-controls">
          {entries.data?.previous_cursor && (
            <button onClick={() => selectWindow(entries.data!.previous_cursor)}>
              Older
            </button>
          )}
          {entries.data?.next_cursor && (
            <button onClick={() => selectWindow(entries.data!.next_cursor)}>
              Newer
            </button>
          )}
          {cursor && <button onClick={() => selectWindow(null)}>Latest</button>}
          <button
            disabled={entries.isFetching}
            onClick={() => entries.refetch()}
          >
            Refresh
          </button>
        </div>
      </header>
      <ErrorNotice
        error={entries.error}
        observedAt={entries.dataUpdatedAt}
        retry={() => {
          if (
            cursor &&
            entries.error instanceof ApiError &&
            entries.error.status === 410
          ) {
            selectWindow(null);
          } else void entries.refetch();
        }}
      />
      {entries.isPending && (
        <p role="status" className="coding-note">
          Loading conversation…
        </p>
      )}
      {entries.data?.items.length === 0 && (
        <p className="coding-note">No messages yet.</p>
      )}
      <ol className="coding-messages">
        {entries.data?.items.map((entry) => (
          <TranscriptEntry key={entry.id} entry={entry} />
        ))}
      </ol>
    </section>
  );
}
