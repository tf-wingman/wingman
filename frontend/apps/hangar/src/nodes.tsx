import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, RefreshCw } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  CopyValue,
  ErrorNotice,
  useConnection,
  useServiceQuery,
} from "@wingman/ui";
import { AddNodeDialog } from "./node-add";
import { RemoveNodeDialog } from "./node-remove";
import "./membership.css";
import { Observed, Status, useDirectory } from "./directory";
import { nodeName, words, type NodePage, type NodeRecord } from "./models";

function NodeInspector({ id, changed }: { id: string; changed: () => void }) {
  const [removing, setRemoving] = useState(false);
  const [search] = useSearchParams();
  const detail = useServiceQuery<NodeRecord>(`nodes/${id}`);
  const node = detail.data;
  return (
    <aside className="inspector" aria-label="Node details">
      <div className="inspector-heading">
        <h2>{node ? nodeName(node) : "Node"}</h2>
        <Link to={`/nodes?${search}`} aria-label="Back to nodes">
          <ArrowLeft size={18} />
        </Link>
      </div>
      <ErrorNotice error={detail.error} retry={() => detail.refetch()} />
      {node && (
        <>
          <CopyValue value={node.id} />
          <dl>
            <div>
              <dt>Role</dt>
              <dd>{words(node.role)}</dd>
            </div>
            <div>
              <dt>Reachability</dt>
              <dd>
                <Status value={node.reachability} />
              </dd>
            </div>
            <div>
              <dt>Last observed</dt>
              <dd>
                <Observed at={node.observed_at} />
              </dd>
            </div>
            <div>
              <dt>SSH port</dt>
              <dd className="mono">{node.ssh.port}</dd>
            </div>
            <div>
              <dt>HTTPS API</dt>
              <dd className="mono">{node.https_base}</dd>
            </div>
            <div>
              <dt>Coordinator</dt>
              <dd>{node.coordinator?.label || "Not provisioned"}</dd>
            </div>
            <div>
              <dt>Membership revision</dt>
              <dd className="mono">{node.membership_revision}</dd>
            </div>
            {node.retired_at && (
              <div>
                <dt>Membership retired</dt>
                <dd>
                  <Observed at={node.retired_at} />
                </dd>
              </div>
            )}
          </dl>
          <Link to={`/instances?node_id=${encodeURIComponent(node.id)}`}>
            View instances on this node
          </Link>
          {!node.retired_at && (
            <div className="form-actions">
              <button
                disabled={node.role === "main"}
                onClick={() => setRemoving(true)}
              >
                Remove membership
              </button>
              {node.role === "main" && (
                <span className="muted">Main is protected.</span>
              )}
            </div>
          )}
          {removing && (
            <RemoveNodeDialog
              node={node}
              close={() => setRemoving(false)}
              changed={changed}
            />
          )}
        </>
      )}
    </aside>
  );
}

export function NodesPage() {
  const [adding, setAdding] = useState(false);
  const { api } = useConnection();
  const cache = useQueryClient();
  const changed = () => {
    void cache.invalidateQueries({ queryKey: [api.base] });
  };
  const { id } = useParams();
  const { result, search, location, retry, controls } =
    useDirectory<NodePage>("nodes");
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Nodes</h1>
        <div className="buttons">
          <button className="primary" onClick={() => setAdding(true)}>
            Add node
          </button>
          <button onClick={() => result.refetch()} disabled={result.isFetching}>
            <RefreshCw size={15} aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>
      <div className={`record-workspace ${id ? "has-detail" : ""}`}>
        <section className="catalog-panel" aria-label="Cluster nodes">
          <ErrorNotice
            error={result.error}
            retry={retry}
            observedAt={result.dataUpdatedAt}
          />
          {!result.data ? (
            result.isLoading && (
              <div className="skeleton" aria-label="Loading nodes" />
            )
          ) : !result.data.items.length ? (
            <div className="empty">No registered nodes.</div>
          ) : (
            <>
              <div className="table-wrap">
                <table>
                  <caption className="sr-only">
                    Cluster nodes and last-known observations
                  </caption>
                  <thead>
                    <tr>
                      <th>Host</th>
                      <th>Role</th>
                      <th>Reachability</th>
                      <th>Last observed</th>
                      <th className="numeric">Instances</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.data.items.map((node) => (
                      <tr
                        key={node.id}
                        className={id === node.id ? "selected" : ""}
                      >
                        <td>
                          <Link
                            to={`/nodes/${node.id}?${search}`}
                            state={location.state}
                          >
                            {nodeName(node)}
                          </Link>
                          <span className="subline mono" title={node.id}>
                            {node.id.slice(0, 8)}…{node.id.slice(-6)}
                          </span>
                        </td>
                        <td>{words(node.role)}</td>
                        <td>
                          <Status value={node.reachability} />
                        </td>
                        <td>
                          <Observed at={node.observed_at} />
                        </td>
                        <td className="numeric mono">{node.instance_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {controls}
            </>
          )}
        </section>
        {id && <NodeInspector key={id} id={id} changed={changed} />}
      </div>
      {adding && (
        <AddNodeDialog close={() => setAdding(false)} changed={changed} />
      )}
    </div>
  );
}
