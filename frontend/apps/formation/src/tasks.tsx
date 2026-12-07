import { Link, useParams, useSearchParams } from "react-router-dom";
import { CopyValue, ErrorNotice, useServiceQuery } from "@wingman/ui";
import { type Task, label, words } from "./models";
import { Attachments } from "./attachments";
import { TaskHistory } from "./history";
import { Observed } from "./common";

export function TaskPage() {
  const { id } = useParams();
  const [search, setSearch] = useSearchParams();
  const current = useServiceQuery<Task>(`tasks/${id}`);
  const sequence = search.get("sequence");
  const historical = useServiceQuery<Task>(
    `tasks/${id}?sequence=${sequence}`,
    !!sequence,
  );
  const result = sequence ? historical : current;
  const task = result.data;
  const back = new URLSearchParams(search);
  for (const key of ["sequence", "cursor", "entry"]) back.delete(key);
  function revision(value: string | null) {
    const next = new URLSearchParams(search);
    next.delete("cursor");
    next.delete("entry");
    if (value) next.set("sequence", value);
    else {
      next.delete("sequence");
      void current.refetch();
    }
    setSearch(next, { state: {} });
  }
  function refresh() {
    if (search.has("cursor")) {
      const next = new URLSearchParams(search);
      next.delete("cursor");
      setSearch(next, { replace: true, state: {} });
    }
    void current.refetch();
    if (sequence) void historical.refetch();
  }
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Task</h1>
        <div className="buttons">
          <Link to={`/board?${back}`}>Back to board</Link>
          <button onClick={refresh}>Refresh</button>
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
            {task.dispatch_state === "uncertain" && (
              <span role="status">
                Delivery unconfirmed. Automatic retries are on hold.
              </span>
            )}
            {task.prior_phase && (
              <span>Saved phase · {words(task.prior_phase)}</span>
            )}
          </div>
          <form
            className="revision-picker"
            aria-label="Task revision"
            key={`${id}:${task.sequence}`}
            onSubmit={(event) => {
              event.preventDefault();
              revision(
                String(new FormData(event.currentTarget).get("sequence")),
              );
            }}
          >
            <label>
              Revision (entry sequence)
              <input
                type="number"
                name="sequence"
                min="1"
                max={current.data?.sequence || task.sequence}
                defaultValue={task.sequence}
                required
              />
            </label>
            <button type="submit">View revision</button>
            <button type="button" onClick={() => revision(null)}>
              Current
            </button>
            <span className="muted">
              {sequence
                ? `Revision ${task.sequence}`
                : `Current · revision ${task.sequence}`}
            </span>
          </form>
          {task.pause && (
            <section className="task-interruption" aria-label="Agent pause">
              <h2>Agent pause</h2>
              <p className="task-text">{task.pause.reason}</p>
              <span>
                {words(task.pause.role)} · <Observed at={task.pause.at} />
              </span>
            </section>
          )}
          {task.stop && (
            <section className="task-interruption" aria-label="Task-wide stop">
              <h2>Task-wide stop · {words(task.stop.state)}</h2>
              <p className="task-text">{task.stop.reason}</p>
              <dl>
                <div>
                  <dt>Issuer</dt>
                  <dd>
                    {words(task.stop.issuer.kind)}
                    {task.stop.issuer.id && ` · ${task.stop.issuer.id}`}
                  </dd>
                </div>
                <div>
                  <dt>Requested</dt>
                  <dd>
                    <Observed at={task.stop.requested_at} />
                  </dd>
                </div>
                <div>
                  <dt>Execution stopped</dt>
                  <dd>
                    {task.stop.stopped_at ? (
                      <Observed at={task.stop.stopped_at} />
                    ) : (
                      "Not confirmed"
                    )}
                  </dd>
                </div>
                <div>
                  <dt>Cancellation cutoff</dt>
                  <dd>
                    <Observed at={task.stop.cutoff_at} />
                  </dd>
                </div>
              </dl>
            </section>
          )}
          <div className="task-detail-grid">
            <div>
              <section aria-label="Original payload">
                <h2>Original payload</h2>
                <h3>{task.original_payload.title}</h3>
                <p className="task-text">{task.original_payload.description}</p>
                <Attachments items={task.original_payload.attachments} />
              </section>
              {JSON.stringify(task.effective_payload) !==
                JSON.stringify(task.original_payload) && (
                <section aria-label="Effective payload">
                  <h2>Effective payload</h2>
                  <h3>{task.effective_payload.title}</h3>
                  <p className="task-text">
                    {task.effective_payload.description}
                  </p>
                  <Attachments items={task.effective_payload.attachments} />
                </section>
              )}
              <TaskHistory key={`${task.id}:${task.sequence}`} task={task} />
            </div>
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
