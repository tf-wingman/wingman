import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { type Api, Dialog, ErrorNotice, type Reference } from "@wingman/ui";
import { AttachmentList, AttachmentPicker } from "./attachment-fields";
import { useAttachmentUpload, type useConfiguredService } from "./coding-api";
import {
  commander,
  FormationLink,
  pageExpired,
  useFormationPage,
  useFormationWrite,
} from "./formation";
import { type Attachment, words } from "./models";

type Interruption = { entry_id: string };
type Task = {
  id: string;
  project: Reference;
  effective_payload: { title: string };
  status: string;
  active_role: "assignee" | "tester" | "fixer" | null;
  roles: Record<string, { agent: Reference } | null>;
  pause: Interruption | null;
  stop: (Interruption & { state: string }) | null;
  dispatch_state?: string | null;
};
type Question = {
  id: string;
  payload: { comment: string };
};
type TaskReceipt = { task_id: string; entry_id: string; status: string };
type TaskInput = {
  payload?: { comment: string; attachments: Attachment[] };
  links?: { question_entry_id?: string };
};
type TaskChange = {
  action: "Resume" | "Stop";
  interruption: string | null;
  taskId: string;
  title: string;
};
const terminal = ["done", "failed", "blocked", "cancelled"];

export function TaskWork({
  api,
  id,
  files,
}: {
  api: Api;
  id: string;
  files: ReturnType<typeof useConfiguredService>;
}) {
  const [cursor, setCursor] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [question, selectQuestion] = useState("");
  const [change, confirm] = useState<TaskChange | null>(null);
  const path = `tasks/${id}`;
  const task = useQuery({
    queryKey: [api.base, path],
    queryFn: ({ signal }) => api.get<Task>(path, signal),
    refetchInterval: ({ state }) =>
      state.data && terminal.includes(state.data.status) ? false : 5000,
  });
  const record = task.data;
  const done = record ? terminal.includes(record.status) : false;
  const questions = useFormationPage<Question>(
    api,
    `${path}/questions`,
    cursor,
    !!record && !done,
  );
  const write = useFormationWrite<TaskReceipt>(
    api,
    path,
    (receipt) => receipt.task_id === id,
    (receipt, submission) => {
      if (submission.path.endsWith("/entries")) {
        const original = submission.body as TaskInput;
        setComment(receipt ? "" : (original.payload?.comment ?? ""));
        setAttachments(receipt ? [] : (original.payload?.attachments ?? []));
        selectQuestion(
          receipt ? "" : (original.links?.question_entry_id ?? ""),
        );
      }
    },
    () => {
      void task.refetch();
      if (cursor) setCursor(null);
      else void questions.refetch();
    },
  );
  const active = record?.active_role
    ? record.roles[record.active_role]?.agent
    : null;
  const interrupted =
    record?.status === "paused"
      ? record.pause?.entry_id
      : record?.status === "stopped_by_user" &&
          record.stop?.state === "confirmed"
        ? record.stop.entry_id
        : undefined;
  const upload = useAttachmentUpload(files.api, (file) =>
    setAttachments((previous) => [...previous, file]),
  );
  const locked = write.busy || !!write.pending;
  const empty = !comment.trim() && !attachments.length;
  const pendingEntry = write.pending?.body as TaskInput | undefined;
  const selected = pendingEntry?.links?.question_entry_id ?? question;
  const currentQuestion = questions.data?.items.some(
    ({ id }) => id === selected,
  );

  function goToQuestions(next: string | null) {
    setCursor(next);
    selectQuestion("");
  }

  function changeTask(action: TaskChange["action"]) {
    if (!record) return;
    confirm({
      action,
      interruption: interrupted ?? null,
      taskId: record.id,
      title: record.effective_payload.title,
    });
  }

  return (
    <section className="coding-managed" aria-labelledby="coding-task-work">
      <header>
        <h3 id="coding-task-work">Task work</h3>
        <FormationLink kind="tasks" id={id}>
          {record ? `${record.effective_payload.title} · ${id}` : `Task ${id}`}
        </FormationLink>
        <button
          type="button"
          disabled={task.isFetching}
          onClick={() => {
            void task.refetch();
            if (record && !done) void questions.refetch();
          }}
        >
          Refresh task
        </button>
      </header>
      <ErrorNotice error={task.error} retry={() => task.refetch()} />
      {task.isPending && <p role="status">Loading task…</p>}
      {record && (
        <>
          <div className="coding-managed-result">
            <p role="status">
              Task {words(record.status).toLowerCase()}
              {record.stop && ` · Stop ${record.stop.state}`}
            </p>
            <FormationLink kind="projects" id={record.project.id}>
              {record.project.label
                ? `${record.project.label} · ${record.project.id}`
                : record.project.id}
            </FormationLink>
            {record.active_role && (
              <p>
                Active {record.active_role}
                {active && (
                  <>
                    {" "}
                    ·{" "}
                    <Link to={`/${active.id}`}>
                      {active.label || active.id}
                    </Link>
                  </>
                )}
              </p>
            )}
          </div>
          {!done && (
            <>
              <form
                className="coding-composer"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (
                    locked ||
                    upload.isPending ||
                    empty ||
                    (selected && !currentQuestion)
                  )
                    return;
                  write.send({
                    path: `${path}/entries`,
                    body: {
                      actor: commander,
                      kind: selected ? "answer" : "comment",
                      payload: { comment, attachments },
                      links: selected ? { question_entry_id: selected } : {},
                    },
                  });
                }}
              >
                <label>
                  Reply to task
                  <select
                    disabled={locked}
                    value={selected}
                    onChange={(event) => selectQuestion(event.target.value)}
                  >
                    <option value="">Comment on task</option>
                    {selected && !currentQuestion && (
                      <option value={selected} disabled>
                        Question {selected}
                      </option>
                    )}
                    {questions.data?.items.map(({ id, payload }) => (
                      <option key={id} value={id}>
                        {payload.comment || `Question ${id}`}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="coding-page-controls">
                  {cursor && (
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => goToQuestions(null)}
                    >
                      First questions page
                    </button>
                  )}
                  {questions.data?.next_cursor && (
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => goToQuestions(questions.data!.next_cursor)}
                    >
                      More questions
                    </button>
                  )}
                </div>
                <ErrorNotice
                  error={questions.error}
                  retry={() => {
                    if (cursor && pageExpired(questions.error))
                      goToQuestions(null);
                    else void questions.refetch();
                  }}
                />
                <label>
                  Task message
                  <textarea
                    value={pendingEntry?.payload?.comment ?? comment}
                    readOnly={locked}
                    onChange={(event) => setComment(event.target.value)}
                  />
                </label>
                <AttachmentList
                  attachments={pendingEntry?.payload?.attachments ?? attachments}
                  disabled={locked}
                  remove={(index) =>
                    setAttachments((previous) =>
                      previous.filter((_, position) => position !== index),
                    )
                  }
                />
                <div className="coding-composer-actions">
                  {files.api && (
                    <AttachmentPicker
                      disabled={locked || attachments.length >= 32}
                      upload={upload}
                    />
                  )}
                  <button
                    className="primary"
                    disabled={
                      locked ||
                      upload.isPending ||
                      empty ||
                      (!!selected && !currentQuestion)
                    }
                  >
                    {selected ? "Answer task question" : "Post task comment"}
                  </button>
                </div>
              </form>
              {upload.error && <p role="alert">{upload.error.message}</p>}
              <ErrorNotice error={files.error} retry={() => files.retry()} />
              <div className="coding-page-controls">
                {record.status !== "stopped_by_user" && (
                  <button disabled={locked} onClick={() => changeTask("Stop")}>
                    Stop task
                  </button>
                )}
                {interrupted && (
                  <button
                    disabled={locked}
                    onClick={() => changeTask("Resume")}
                  >
                    Resume task
                  </button>
                )}
              </div>
            </>
          )}
        </>
      )}
      {change && (
        <ChangeDialog
          target={change}
          close={() => confirm(null)}
          submit={(reason) => {
            write.send({
              path: `tasks/${change.taskId}/${change.action === "Stop" ? "stops" : "resumptions"}`,
              body:
                change.action === "Stop"
                  ? { actor: commander, reason }
                  : {
                      actor: commander,
                      reason,
                      interruption_entry_id: change.interruption,
                    },
            });
            confirm(null);
          }}
        />
      )}
      {write.pending && !write.busy && (
        <button onClick={() => write.retry()}>Retry task action</button>
      )}
      {write.busy && <p role="status">Submitting task action…</p>}
      {write.error && <p role="alert">{write.error.message}</p>}
      {write.receipt && (
        <p role="status">
          Recorded {words(write.receipt.status).toLowerCase()} · Entry{" "}
          {write.receipt.entry_id}
        </p>
      )}
    </section>
  );
}

function ChangeDialog({
  target,
  close,
  submit,
}: {
  target: TaskChange;
  close: () => void;
  submit: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <Dialog title={`${target.action} task`} close={close}>
      <form
        className="coding-new-thread"
        onSubmit={(event) => {
          event.preventDefault();
          if (reason.trim()) submit(reason);
        }}
      >
        <p>{target.title}</p>
        {target.interruption && target.action === "Resume" && (
          <p>Interruption {target.interruption}</p>
        )}
        <label>
          Reason
          <input
            required
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        <div className="dialog-actions">
          <button type="button" onClick={close}>
            Close
          </button>
          <button type="submit" className="primary" disabled={!reason.trim()}>
            {target.action} task
          </button>
        </div>
      </form>
    </Dialog>
  );
}
