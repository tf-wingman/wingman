import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  CopyValue,
  ErrorNotice,
  useConnection,
  useServiceQuery,
} from "@wingman/ui";
import { type Task, type Attachment, label, words } from "./models";

export function Attachments({ items }: { items: Attachment[] }) {
  const { meta } = useConnection();
  return (
    <ul className="task-attachments">
      {items.map((file, index) => (
        <li key={`${index}:${file.hash}`}>
          {meta?.public_web_bases.file_store ? (
            <a
              target="_blank"
              rel="noreferrer"
              href={`${meta.public_web_bases.file_store.replace(/\/$/, "")}/files/${file.hash}`}
            >
              {file.filename}
            </a>
          ) : (
            <span>{file.filename}</span>
          )}
          <CopyValue value={file.hash} />
        </li>
      ))}
    </ul>
  );
}

export function TaskPage() {
  const { id } = useParams();
  const [search] = useSearchParams();
  const result = useServiceQuery<Task>(`tasks/${id}`);
  const task = result.data;
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Task</h1>
        <div className="buttons">
          <Link to={`/board?${search}`}>Back to board</Link>
          <button onClick={() => result.refetch()}>Refresh</button>
        </div>
      </div>
      <ErrorNotice
        error={result.error}
        retry={() => result.refetch()}
        observedAt={result.dataUpdatedAt}
      />
      {!task && result.isLoading && (
        <div className="skeleton" aria-label="Loading task" />
      )}
      {task && (
        <>
          <div className="task-heading">
            <span>{label(task.project)}</span>
            <h2>{task.effective_payload.title}</h2>
            <CopyValue value={task.id} />
            <span className={`status status-${task.status}`}>
              {words(task.status)}
            </span>
            {task.prior_phase && (
              <span>Saved phase · {words(task.prior_phase)}</span>
            )}
          </div>
          <div className="task-detail-grid">
            <section aria-label="Original payload">
              <h2>Original payload</h2>
              <h3>{task.original_payload.title}</h3>
              <p className="task-text">{task.original_payload.description}</p>
              <Attachments items={task.original_payload.attachments} />
            </section>
            <aside aria-label="Immutable assignments">
              <h2>Assignments</h2>
              <dl>
                {Object.entries(task.roles).map(([role, assignment]) => (
                  <div key={role}>
                    <dt>{words(role)}</dt>
                    <dd>
                      {assignment ? (
                        <>
                          <span>{label(assignment.agent)}</span>
                          <small>
                            {assignment.node?.label || "Unknown node"}
                          </small>
                          <CopyValue value={assignment.agent.id} />
                        </>
                      ) : (
                        "Not assigned"
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
              {!!task.related_task_ids.length && (
                <>
                  <h3>Related tasks</h3>
                  <ul>
                    {task.related_task_ids.map((related) => (
                      <li key={related}>
                        <Link to={`/tasks/${related}`}>{related}</Link>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {task.successor_id && (
                <Link to={`/tasks/${task.successor_id}`}>Successor task</Link>
              )}
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
