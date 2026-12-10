import "./transcript.css";
import { CopyText, WorkEvidence } from "./work-evidence";
import { useLayoutEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ApiError,
  ErrorNotice,
  useConnection,
  useServiceQuery,
  type Api,
} from "@wingman/ui";
import {
  type Entry,
  type EntryWindow,
  type WorkSummary,
  words,
} from "./models";

const primary = (entry: Entry) =>
  entry.kind === "result" ||
  entry.kind === "output" ||
  ["error", "safety_error", "timeout"].includes(entry.kind) ||
  (entry.kind === "input" && entry.actor.kind === "commander");

function groups(entries: Entry[]) {
  const rows: { visible: boolean; entries: Entry[] }[] = [];
  for (const entry of entries) {
    const visible = !!entry.work || primary(entry);
    const previous = rows.at(-1);
    if (!visible && previous && !previous.visible) previous.entries.push(entry);
    else rows.push({ visible, entries: [entry] });
  }
  return rows;
}

function Reply({
  text,
  paths,
  reveal,
}: {
  text: string;
  paths?: string[];
  reveal?: (path: string) => void;
}) {
  return (
    <div className="coding-markdown">
      <Markdown
        skipHtml
        disallowedElements={["img"]}
        remarkPlugins={[remarkGfm]}
        components={{
          table: ({ children }) => (
            <div className="coding-table-scroll">
              <table>{children}</table>
            </div>
          ),
          code: ({ node: _node, children, ...props }) => {
            void _node;
            if (
              typeof children === "string" &&
              paths?.includes(children) &&
              reveal
            ) {
              return (
                <button
                  className="coding-file-link"
                  type="button"
                  onClick={() => reveal(children)}
                >
                  <code>{children}</code>
                </button>
              );
            }
            return <code {...props}>{children}</code>;
          },
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}

function TranscriptEntry({
  entry,
  fileStore,
  instanceId,
  compact = false,
  reveal,
}: {
  entry: Entry;
  instanceId: string;
  fileStore?: Api;
  compact?: boolean;
  reveal?: (path: string) => void;
}) {
  const { meta } = useConnection();
  const projectBase = meta?.public_web_bases.formation?.replace(/\/$/, "");
  const filesBase = meta?.public_web_bases.file_store?.replace(/\/$/, "");
  const task = entry.task_ref;
  const prompt = entry.kind === "input" && entry.actor.kind === "commander";
  const reply = entry.kind === "result" || entry.kind === "output";
  const original = entry.commander_text ?? entry.source_text;
  const oldPrepared =
    prompt && original == null && entry.text.startsWith("Wingman agent:");
  const content =
    original ??
    (oldPrepared
      ? entry.text.split("\n\nCommander message:\n", 2)[1]
      : entry.text);
  return (
    <li
      className="coding-message"
      data-role={
        prompt ? "prompt" : reply ? "reply" : compact ? "activity" : "notice"
      }
      id={`entry-${entry.sequence}`}
    >
      <article>
        {!prompt && (
          <header
            className={
              reply && entry.actor.id === instanceId
                ? "coding-visually-hidden"
                : undefined
            }
          >
            <strong>
              {reply ? entry.actor_label || "Assistant" : words(entry.kind)}
            </strong>
            <time
              title={new Date(entry.at).toLocaleString()}
              dateTime={entry.at}
            >
              {new Date(entry.at).toLocaleTimeString([], {
                hour: "numeric",
                minute: "2-digit",
              })}
            </time>
          </header>
        )}
        {reply ? (
          <>
            <Reply
              text={content ?? entry.text}
              paths={entry.work?.paths}
              reveal={reveal}
            />
            <CopyText text={content ?? entry.text} label="Copy reply" />
          </>
        ) : (
          content && <div className="coding-message-text">{content}</div>
        )}
        {(oldPrepared || (original != null && original !== entry.text)) && (
          <details className="coding-input-detail">
            <summary title="Prepared input">Prepared input</summary>
            <div className="coding-message-text">{entry.text}</div>
          </details>
        )}
        {(entry.attachments.length > 0 || task || entry.delivery_state) && (
          <footer>
            {entry.attachments.map((file, index) =>
              fileStore ? (
                <a
                  key={index}
                  href={fileStore.url(
                    `files/${file.hash}/content?filename=${encodeURIComponent(file.filename)}`,
                  )}
                  title={file.hash}
                >
                  {file.filename}
                </a>
              ) : filesBase ? (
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

// Only detached readers need a bookmark. Follow the live edge for all other threads.
type Bookmark = { entry?: string; block: number; offset: number; top: number };
const bookmarks = new Map<string, Bookmark>();

function readingPosition(box: HTMLElement): Bookmark {
  const top = box.getBoundingClientRect().top;
  const entry = Array.from(
    box.querySelectorAll<HTMLElement>(".coding-message[id]"),
  ).find((row) => row.getBoundingClientRect().bottom > top);
  const blocks = Array.from(
    entry?.querySelectorAll<HTMLElement>(".coding-markdown > *") ?? [],
  );
  const block = blocks.findIndex(
    (child) => child.getBoundingClientRect().bottom > top,
  );
  const anchor = blocks[block] ?? entry;
  return {
    entry: entry?.id,
    block,
    offset: anchor ? top - anchor.getBoundingClientRect().top : 0,
    top: box.scrollTop,
  };
}

function restorePosition(box: HTMLElement, position: Bookmark) {
  const entry = position.entry && document.getElementById(position.entry);
  const anchor =
    entry &&
    (entry.querySelectorAll(".coding-markdown > *")[position.block] ?? entry);
  box.scrollTop =
    anchor && box.contains(anchor)
      ? box.scrollTop +
        anchor.getBoundingClientRect().top -
        box.getBoundingClientRect().top +
        position.offset
      : position.top;
}

export function Transcript({
  id,
  instanceId,
  fileStore,
  live,
}: {
  id: string;
  instanceId: string;
  fileStore?: Api;
  live?: {
    text: string;
    outputId?: string | null;
    active: boolean;
    work?: WorkSummary;
  };
}) {
  const [search, setSearch] = useSearchParams();
  const cursor = search.get("entries");
  const query = new URLSearchParams({ limit: "50" });
  if (cursor) query.set("cursor", cursor);
  const entries = useServiceQuery<EntryWindow>(
    `conversations/${id}/entries?${query}`,
  );
  const showLive =
    live &&
    !cursor &&
    (live.active ||
      (live.outputId &&
        !entries.data?.items.some((entry) => entry.id === live.outputId)));
  const liveText = showLive ? live.text : "";
  const { api } = useConnection();
  const scope = JSON.stringify([api.base, id, cursor]);
  const displayed = useRef("");
  const scroll = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(!cursor);
  const [target, setTarget] = useState<{ turn: string; path: string }>();
  const follow = useRef(!cursor);
  const liveWork = showLive ? live.work : undefined;
  useLayoutEffect(() => {
    const box = scroll.current;
    if (!box || !entries.data) return;
    if (displayed.current !== scope) {
      displayed.current = scope;
      const position = bookmarks.get(scope);
      follow.current = !position && !cursor;
      setFollowing(follow.current);
      if (position) {
        restorePosition(box, position);
        return;
      }
      box.scrollTop = cursor ? 0 : box.scrollHeight;
    } else if (follow.current && !cursor) {
      box.scrollTop = box.scrollHeight;
    }
  }, [scope, cursor, entries.data, liveText, liveWork]);

  function jumpLatest() {
    if (cursor) {
      selectWindow(null);
    } else if (scroll.current) {
      scroll.current.scrollTop = scroll.current.scrollHeight;
    }
  }

  const rows = groups(entries.data?.items ?? []).flatMap(
    ({ visible, entries: group }) => {
      const first = group[0];
      if (!visible) {
        return [
          <li key={first.id} className="coding-activity">
            <details>
              <summary>
                Conversation details <span>{group.length}</span>
              </summary>
              <ol className="coding-messages">
                {group.map((entry) => (
                  <TranscriptEntry
                    key={entry.id}
                    entry={entry}
                    instanceId={instanceId}
                    fileStore={fileStore}
                    compact
                  />
                ))}
              </ol>
            </details>
          </li>,
        ];
      }
      const rendered = [];
      if (first.work) {
        rendered.push(
          <WorkEvidence
            key={first.work.request_id}
            instanceId={instanceId}
            work={first.work}
            target={target?.turn === first.work.request_id ? target : undefined}
          />,
        );
      }
      rendered.push(
        <TranscriptEntry
          key={first.id}
          entry={first}
          instanceId={instanceId}
          fileStore={fileStore}
          reveal={
            first.work
              ? (path) => setTarget({ turn: first.work!.request_id, path })
              : undefined
          }
        />,
      );
      return rendered;
    },
  );
  if (liveWork) {
    rows.push(
      <WorkEvidence
        key={liveWork.request_id}
        instanceId={instanceId}
        work={liveWork}
        active={live?.active}
      />,
    );
  }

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
        <h3 id="coding-conversation-title" className="coding-visually-hidden">
          Conversation
        </h3>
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
          {(cursor || !following) && (
            <button onClick={jumpLatest}>Jump to latest</button>
          )}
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
      <div
        className="coding-history"
        ref={scroll}
        onScroll={(event) => {
          const box = event.currentTarget;
          follow.current =
            box.scrollHeight - box.scrollTop - box.clientHeight < 48;
          setFollowing(follow.current);
          if (displayed.current !== scope) return;
          bookmarks.delete(scope);
          if (!follow.current || cursor) {
            bookmarks.set(scope, readingPosition(box));
            if (bookmarks.size > 64)
              bookmarks.delete(bookmarks.keys().next().value!);
          }
        }}
      >
        {entries.data?.items.length === 0 && !showLive && (
          <p className="coding-note coding-no-messages">No messages yet</p>
        )}
        <ol className="coding-messages">{rows}</ol>
        {showLive && live.active && !liveWork && (
          <p className="coding-working" role="status">
            Working…
          </p>
        )}
        {liveText && (
          <div
            className="coding-message coding-live-message"
            data-role="reply"
            aria-label="Live output"
          >
            <Reply text={liveText} />
          </div>
        )}
      </div>
    </section>
  );
}
