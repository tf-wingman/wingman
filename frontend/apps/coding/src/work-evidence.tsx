import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ErrorNotice, useConnection } from "@wingman/ui";
import { type WorkReport, type WorkSummary, words } from "./models";

function count(n: number, singular: string, plural = singular + "s") {
  return `${n} ${n === 1 ? singular : plural}`;
}

export function CopyText({ text, label }: { text: string; label: string }) {
  const [notice, setNotice] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setNotice("Copied");
    } catch {
      const element = document.createElement("textarea");
      const previous = document.activeElement;
      element.className = "coding-visually-hidden";
      element.value = text;
      document.body.append(element);
      element.select();
      try {
        setNotice(
          document.execCommand("copy")
            ? "Copied"
            : "Select the text to copy it",
        );
      } finally {
        element.remove();
        if (previous instanceof HTMLElement)
          previous.focus({ preventScroll: true });
      }
    }
  }
  return (
    <span className="coding-copy">
      <button
        type="button"
        onClick={() => void copy()}
        aria-label={label}
        title={label}
      >
        <svg
          width="14"
          height="14"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.3"
          aria-hidden="true"
        >
          <rect x="5.5" y="5.5" width="8" height="8" rx="1.2" />
          <path d="M10.5 3.7v-1a.9.9 0 0 0-.9-.9H3.5a.9.9 0 0 0-.9.9v6.1c0 .5.4.9.9.9h.8" />
        </svg>
      </button>
      {notice && <span role="status">{notice}</span>}
    </span>
  );
}

export function WorkEvidence({
  instanceId,
  work,
  active = false,
  target,
}: {
  instanceId: string;
  work: WorkSummary;
  active?: boolean;
  target?: { path: string };
}) {
  const { api } = useConnection();
  const [open, setOpen] = useState(false);
  const disclosure = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (target && disclosure.current) disclosure.current.open = true;
  }, [target]);
  const path = `instances/${instanceId}/turns/${work.request_id}/work`;
  const report = useQuery({
    queryKey: [api.base, path, active],
    queryFn: ({ signal }) => api.get<WorkReport | null>(path, signal),
    enabled: open,
    refetchInterval: active && open ? 1200 : false,
  });
  useEffect(() => {
    if (!target || !report.data || !open) return;
    const file = Array.from(
      disclosure.current?.querySelectorAll<HTMLDetailsElement>(
        "details[data-path]",
      ) ?? [],
    ).find((detail) => detail.dataset.path === target.path);
    if (file) {
      file.open = true;
      file.querySelector("summary")?.focus({ preventScroll: true });
      file.scrollIntoView({ block: "nearest" });
    }
  }, [report.data, open, target]);
  const labels = [
    work.files_changed
      ? count(work.files_changed, "file changed", "files changed")
      : work.file_operations
        ? count(work.file_operations, "file operation")
        : "",
    work.commands ? count(work.commands, "command") : "",
    work.failed ? count(work.failed, "failed operation") : "",
    work.omitted ? `${work.omitted} omitted` : "",
  ].filter(Boolean);
  return (
    <li className="coding-work">
      <details
        ref={disclosure}
        onToggle={(event) => setOpen(event.currentTarget.open)}
      >
        <summary>
          <span>{labels.join(" · ")}</span>
        </summary>
        {open && (
          <div className="coding-work-items">
            {report.isPending && <span role="status">Loading work…</span>}
            <ErrorNotice error={report.error} retry={() => report.refetch()} />
            {report.data === null && <span>Work evidence is unavailable.</span>}
            {report.data?.items.map((item) =>
              item.kind === "command" ? (
                <details key={item.id} className="coding-work-item">
                  <summary>
                    <code>{item.command ?? "Command"}</code>
                    <span className="coding-work-state" data-state={item.state}>
                      {item.exit_code == null
                        ? words(item.state)
                        : `Exit ${item.exit_code}`}
                    </span>
                  </summary>
                  {item.output ? (
                    <pre className="coding-excerpt">{item.output}</pre>
                  ) : (
                    <p>No output excerpt available.</p>
                  )}
                  {item.command && (
                    <CopyText text={item.command} label="Copy command" />
                  )}
                </details>
              ) : (
                <div key={item.id}>
                  {item.files.map((file) => (
                    <details
                      key={file.path}
                      data-path={file.path}
                      className="coding-work-item"
                    >
                      <summary>
                        <code title={file.path}>{file.path}</code>
                        <span
                          className="coding-work-state"
                          data-state={item.state}
                        >
                          {words(
                            item.state === "completed"
                              ? (file.change ?? "changed")
                              : item.state,
                          )}
                        </span>
                      </summary>
                      {file.diff ? (
                        <pre
                          className="coding-excerpt"
                          aria-label={`Diff for ${file.path}`}
                        >
                          {file.diff.split("\n").map((line, index) => (
                            <span key={index} data-diff={line[0]}>
                              {line}
                              {"\n"}
                            </span>
                          ))}
                        </pre>
                      ) : (
                        <p>No diff excerpt available.</p>
                      )}
                      <CopyText text={file.path} label="Copy path" />
                    </details>
                  ))}
                  {!item.files.length && (
                    <p>File operation · {words(item.state)}</p>
                  )}
                  {item.omitted_files > 0 && (
                    <p>
                      {count(
                        item.omitted_files,
                        "path omitted",
                        "paths omitted",
                      )}
                    </p>
                  )}
                </div>
              ),
            )}
          </div>
        )}
      </details>
      {active && work.current && (
        <p className="coding-working" role="status">
          {work.current}
        </p>
      )}
    </li>
  );
}
