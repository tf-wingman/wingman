import { ArrowLeft, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  CopyValue,
  ErrorNotice,
  useServiceQuery,
  type Page,
} from "@wingman/ui";
import { Observed, Status, useDirectory } from "./directory";
import {
  nodeName,
  words,
  type InstanceRecord,
  type NodeRecord,
} from "./models";
import { useChoices } from "./catalog-model";

function InstanceFilters({
  initial,
  apply,
}: {
  initial: URLSearchParams;
  apply: (values: URLSearchParams) => void;
}) {
  const nodes = useChoices<NodeRecord>("nodes");
  const groups = useChoices<{ id: string; name: string }>("groups");
  const templates = useChoices<{ id: string; name: string }>("templates");
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      ["node_id", "group_id", "template_id", "status"].map((key) => [
        key,
        initial.get(key) || "",
      ]),
    ),
  );
  function choice(
    label: string,
    key: string,
    options: { id: string; name: string }[],
  ) {
    return (
      <label>
        {label}
        <select
          name={key}
          value={values[key]}
          onChange={(event) =>
            setValues({ ...values, [key]: event.target.value })
          }
        >
          <option value="">
            All {label === "Status" ? "statuses" : label.toLowerCase() + "s"}
          </option>
          {values[key] &&
            !options.some((option) => option.id === values[key]) && (
              <option value={values[key]}>
                Selected {label.toLowerCase()} · {values[key].slice(0, 12)}
              </option>
            )}
          {options.map((option) => (
            <option key={option.id} value={option.id}>
              {option.name}
            </option>
          ))}
        </select>
      </label>
    );
  }
  return (
    <form
      className="filters"
      onSubmit={(event) => {
        event.preventDefault();
        const next = new URLSearchParams();
        for (const [key, value] of Object.entries(values))
          if (value) next.set(key, value);
        apply(next);
      }}
    >
      {choice(
        "Node",
        "node_id",
        nodes.items.map((node) => ({ id: node.id, name: nodeName(node) })),
      )}
      {choice("Group", "group_id", groups.items)}
      {choice("Template", "template_id", templates.items)}
      {choice(
        "Status",
        "status",
        ["provisioning", "idle", "running", "paused", "uncertain", "ended"].map(
          (status) => ({ id: status, name: words(status) }),
        ),
      )}
      {(
        [
          ["nodes", nodes],
          ["groups", groups],
          ["templates", templates],
        ] as const
      ).map(([label, choices]) => (
        <div key={label} hidden={!choices.hasNextPage && !choices.error}>
          {choices.hasNextPage && (
            <button
              type="button"
              disabled={choices.isFetchingNextPage}
              onClick={() => choices.fetchNextPage()}
            >
              More {label}
            </button>
          )}
          <ErrorNotice
            error={choices.error}
            retry={() =>
              choices.isFetchNextPageError
                ? choices.fetchNextPage()
                : choices.refetch()
            }
          />
        </div>
      ))}
      <button type="submit">Filter</button>
      <Link to="/instances">Clear filters</Link>
    </form>
  );
}

function InstanceInspector({ id }: { id: string }) {
  const [search] = useSearchParams();
  const detail = useServiceQuery<InstanceRecord>(`instances/${id}`);
  const agent = detail.data;
  return (
    <aside className="inspector" aria-label="Instance details">
      <div className="inspector-heading">
        <h2>{agent?.label || "Instance"}</h2>
        <Link to={`/instances?${search}`} aria-label="Back to instances">
          <ArrowLeft size={18} />
        </Link>
      </div>
      <ErrorNotice error={detail.error} retry={() => detail.refetch()} />
      {agent && (
        <>
          <CopyValue value={agent.id} />
          <dl>
            <div>
              <dt>Node</dt>
              <dd>
                <Link to={`/nodes/${agent.node.id}`}>
                  {agent.node.label || agent.node.id}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>
                <Status value={agent.status} />
              </dd>
            </div>
            <div>
              <dt>Node reachability</dt>
              <dd>
                <Status value={agent.reachability} />
              </dd>
            </div>
            <div>
              <dt>Last observed</dt>
              <dd>
                <Observed at={agent.observed_at} />
              </dd>
            </div>
            <div>
              <dt>Group</dt>
              <dd>
                {agent.group.label || agent.group.id} · Revision{" "}
                {agent.bound_revisions.group}
              </dd>
            </div>
            <div>
              <dt>Template</dt>
              <dd>
                {agent.template.label || agent.template.id} · Revision{" "}
                {agent.bound_revisions.template}
              </dd>
            </div>
            <div>
              <dt>Harness</dt>
              <dd>
                {agent.harness.label || agent.harness.id} · Revision{" "}
                {agent.bound_revisions.harness}
              </dd>
            </div>
            <div>
              <dt>Workspace</dt>
              <dd className="mono">{agent.workspace}</dd>
            </div>
            <div>
              <dt>Coding tool</dt>
              <dd>{agent.connector}</dd>
            </div>
            <div>
              <dt>Model</dt>
              <dd className="mono">{agent.model}</dd>
            </div>
            <div>
              <dt>Reasoning effort</dt>
              <dd>{agent.effort}</dd>
            </div>
            <div>
              <dt>Thread reference</dt>
              <dd className="mono">{agent.thread_ref || "Not bound"}</dd>
            </div>
            {agent.ended_at && (
              <div>
                <dt>Ended</dt>
                <dd>
                  <Observed at={agent.ended_at} /> ·{" "}
                  {agent.end_reason && words(agent.end_reason)}
                </dd>
              </div>
            )}
          </dl>
          {agent.conversation_id && (
            <>
              <Link to={`/conversations/${agent.conversation_id}`}>
                Open Conversation
              </Link>
              <CopyValue value={agent.conversation_id} />
            </>
          )}
        </>
      )}
    </aside>
  );
}

export function InstancesPage() {
  const { id } = useParams();
  const { result, search, setSearch, location, retry, controls } = useDirectory<
    Page<InstanceRecord>
  >("instances", ["node_id", "group_id", "template_id", "status"]);
  const filterKey = new URLSearchParams(search);
  filterKey.delete("cursor");
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Instances</h1>
        <button disabled={result.isFetching} onClick={() => result.refetch()}>
          <RefreshCw size={15} aria-hidden="true" />
          Refresh
        </button>
      </div>
      <div className={`record-workspace ${id ? "has-detail" : ""}`}>
        <section className="catalog-panel" aria-label="Registered instances">
          <InstanceFilters
            key={filterKey.toString()}
            initial={search}
            apply={(next) => {
              setSearch(next, { state: { previousCursors: [] } });
            }}
          />
          <ErrorNotice
            error={result.error}
            retry={retry}
            observedAt={result.dataUpdatedAt}
          />
          {!result.data ? (
            result.isLoading && (
              <div className="skeleton" aria-label="Loading instances" />
            )
          ) : !result.data.items.length ? (
            <div className="empty">
              {filterKey.size
                ? "No instances match these filters."
                : "No registered instances."}
            </div>
          ) : (
            <>
              <div className="table-wrap">
                <table>
                  <caption className="sr-only">
                    Registered agent instances
                  </caption>
                  <thead>
                    <tr>
                      <th>Instance</th>
                      <th>Host</th>
                      <th>Group</th>
                      <th>Status</th>
                      <th>Node reachability</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.data.items.map((agent) => (
                      <tr
                        key={agent.id}
                        className={id === agent.id ? "selected" : ""}
                      >
                        <td>
                          <Link
                            to={`/instances/${agent.id}?${search}`}
                            state={location.state}
                          >
                            {agent.label}
                          </Link>
                          <span className="subline mono" title={agent.id}>
                            {agent.id.slice(0, 8)}…{agent.id.slice(-6)}
                          </span>
                        </td>
                        <td>{agent.node.label || agent.node.id}</td>
                        <td>{agent.group.label || agent.group.id}</td>
                        <td>
                          <Status value={agent.status} />
                        </td>
                        <td>
                          <Status value={agent.reachability} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {controls}
            </>
          )}
        </section>
        {id && <InstanceInspector key={id} id={id} />}
      </div>
    </div>
  );
}
