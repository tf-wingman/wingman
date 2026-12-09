import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { type Api, ErrorNotice } from "@wingman/ui";
import { AttachmentList, AttachmentPicker } from "./attachment-fields";
import { useAttachmentUpload, type useConfiguredService } from "./coding-api";
import {
  commander,
  FormationLink,
  pageExpired,
  useFormationPage,
  useFormationWrite,
} from "./formation";
import { type Attachment, type Instance, words } from "./models";

type ProjectRequest = {
  request_id: string;
  project_id: string;
  manager_id: string;
  dispatch_id: string;
  state: string;
  task_ids: string[];
  conversation_id: string | null;
  input_entry_id: string | null;
  output_entry_id: string | null;
  error_code: string | null;
};
type Payload = { comment: string; attachments: Attachment[] };

export function ProjectRequests({
  api,
  instance,
  projectId,
  files,
}: {
  api: Api;
  instance: Instance;
  projectId: string;
  files: ReturnType<typeof useConfiguredService>;
}) {
  const path = `projects/${projectId}/requests`;
  const [cursor, setCursor] = useState<string | null>(null);
  const [selected, select] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const requests = useFormationPage<ProjectRequest>(api, path, cursor);
  const write = useFormationWrite<ProjectRequest>(
    api,
    path,
    (receipt) => receipt.project_id === projectId,
    (receipt, submission) => {
      if (!receipt) {
        const { payload } = submission.body as { payload: Payload };
        setComment(payload.comment);
        setAttachments(payload.attachments);
        return;
      }
      select(receipt.request_id);
      setComment("");
      setAttachments([]);
      if (cursor) setCursor(null);
      else void requests.refetch();
    },
  );
  const sent = (write.pending?.body as { payload?: Payload } | undefined)
    ?.payload;
  const requestId = selected ?? requests.data?.items[0]?.request_id;
  const request = useQuery({
    queryKey: [api.base, path, "request", requestId],
    enabled: !!requestId,
    queryFn: ({ signal }) =>
      api.get<ProjectRequest>(`${path}/${requestId}`, signal),
    refetchInterval: ({ state }) =>
      state.data && ["queued", "pending", "running"].includes(state.data.state)
        ? 1800
        : false,
  });
  const active =
    request.data ??
    requests.data?.items.find(({ request_id }) => request_id === requestId) ??
    (write.receipt?.request_id === requestId ? write.receipt : undefined);
  const attach = useAttachmentUpload(files.api, (file) =>
    setAttachments((previous) => [...previous, file]),
  );
  const disabled = !!write.pending || write.busy;

  function goToPage(next: string | null) {
    setCursor(next);
    select(null);
  }
  return (
    <section
      className="coding-managed"
      aria-labelledby="coding-project-requests"
    >
      <header>
        <h3 id="coding-project-requests">Project requests</h3>
        <FormationLink kind="projects" id={projectId}>
          Project {projectId}
        </FormationLink>
      </header>
      <ErrorNotice
        error={requests.error}
        retry={() => {
          if (cursor && pageExpired(requests.error)) goToPage(null);
          else void requests.refetch();
        }}
      />
      {requests.data?.items.length ? (
        <label>
          Request
          <select
            value={requestId}
            onChange={(event) => select(event.target.value)}
          >
            {requestId &&
              !requests.data.items.some(
                ({ request_id }) => request_id === requestId,
              ) && <option value={requestId}>{requestId}</option>}
            {requests.data.items.map((entry) => (
              <option key={entry.request_id} value={entry.request_id}>
                {entry.request_id} ·{" "}
                {words(
                  entry.request_id === active?.request_id
                    ? active.state
                    : entry.state,
                )}
              </option>
            ))}
          </select>
        </label>
      ) : requests.isPending ? (
        <p role="status">Loading requests…</p>
      ) : (
        <p>No project requests on this page.</p>
      )}
      <div className="coding-page-controls">
        {cursor && (
          <button onClick={() => goToPage(null)}>First requests page</button>
        )}
        {requests.data?.next_cursor && (
          <button onClick={() => goToPage(requests.data!.next_cursor)}>
            More requests
          </button>
        )}
      </div>
      <ErrorNotice error={request.error} retry={() => request.refetch()} />
      {active && (
        <div
          className="coding-managed-result"
          aria-label="Project request receipt"
        >
          <p role="status">
            Request {words(active.state).toLowerCase()}
            {active.error_code && ` · ${words(active.error_code)}`}
          </p>
          <Link to={`/${active.manager_id}`}>
            Manager{" "}
            {active.manager_id === instance.id
              ? instance.label
              : active.manager_id}
          </Link>
          {active.task_ids.length > 0 && (
            <ul>
              {active.task_ids.map((id) => (
                <li key={id}>
                  <FormationLink kind="tasks" id={id}>
                    Task {id}
                  </FormationLink>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {(!instance.ended_at || write.pending) && (
        <form
          className="coding-composer"
          onSubmit={(event) => {
            event.preventDefault();
            if (write.pending) write.retry();
            else if (
              !attach.isPending &&
              (comment.trim() || attachments.length)
            ) {
              write.send({
                path,
                body: { actor: commander, payload: { comment, attachments } },
              });
            }
          }}
        >
          <label>
            Request for project manager
            <textarea
              value={sent?.comment ?? comment}
              readOnly={disabled}
              onChange={(event) => setComment(event.target.value)}
            />
          </label>
          <AttachmentList
            disabled={disabled}
            attachments={sent?.attachments ?? attachments}
            remove={(index) =>
              setAttachments((previous) =>
                previous.filter((_, position) => position !== index),
              )
            }
          />
          <div className="coding-composer-actions">
            {files.api && (
              <AttachmentPicker
                disabled={disabled || attachments.length >= 32}
                upload={attach}
              />
            )}
            <button
              className="primary"
              type="submit"
              disabled={
                write.busy ||
                attach.isPending ||
                (!write.pending && !comment.trim() && !attachments.length)
              }
            >
              {write.busy
                ? "Submitting…"
                : write.pending
                  ? "Retry project request"
                  : "Send project request"}
            </button>
          </div>
          {write.error && <p role="alert">{write.error.message}</p>}
          {attach.error && <p role="alert">{attach.error.message}</p>}
          <ErrorNotice error={files.error} retry={() => files.retry()} />
        </form>
      )}
    </section>
  );
}
