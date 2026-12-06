import { useSearchParams } from "react-router-dom";
import {
  ConfigPage,
  ErrorNotice,
  useConnection,
  useServiceQuery,
  type Reference,
} from "@wingman/ui";
import { useChoices } from "./catalog-model";
import { Observed } from "./directory";
import { nodeName, words, type NodeRecord } from "./models";

type Drift = {
  different: boolean;
  observed_nodes: { node: Reference; handles: object; observed_at: string }[];
  unknown_nodes: { node: Reference; reason: string }[];
};

function HandleDrift({ value }: { value: unknown }) {
  const drift = value as Drift | null;
  return (
    <section className="form-section" aria-label="Commander handle drift">
      <h2>Commander handle mappings</h2>
      {!drift ? (
        <p>No mapping observations available.</p>
      ) : (
        <>
          <p>
            {drift.different
              ? "Mappings differ between observed nodes."
              : drift.observed_nodes.length
                ? "Observed mappings agree."
                : "No node mappings observed."}
            {!!drift.unknown_nodes.length && " Some nodes are unknown."}
          </p>
          <div
            className="table-wrap"
            tabIndex={0}
            role="region"
            aria-label="Per-node handle observations"
          >
            <table>
              <caption className="sr-only">
                Per-node handle observations
              </caption>
              <thead>
                <tr>
                  <th>Node</th>
                  <th>Mapping</th>
                  <th>Last observed</th>
                </tr>
              </thead>
              <tbody>
                {drift.observed_nodes.map((row) => (
                  <tr key={row.node.id}>
                    <td>{row.node.label || row.node.id}</td>
                    <td className="mono stored-text">
                      {JSON.stringify(row.handles, null, 2)}
                    </td>
                    <td>
                      <Observed at={row.observed_at} />
                    </td>
                  </tr>
                ))}
                {drift.unknown_nodes.map((row) => (
                  <tr key={row.node.id}>
                    <td>{row.node.label || row.node.id}</td>
                    <td>Unknown · {words(row.reason)}</td>
                    <td>—</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

export function HangarConfigPage() {
  const [search, setSearch] = useSearchParams();
  const { meta } = useConnection();
  const nodes = useChoices<NodeRecord>("nodes");
  const target = search.get("node_id") || meta!.node!.id;
  const detail = useServiceQuery<NodeRecord>(`nodes/${target}`);
  return (
    <ConfigPage
      key={target}
      nodeTarget={{
        id: target,
        label: detail.data ? nodeName(detail.data) : target,
      }}
      renderTarget={(locked) => (
        <section className="form-section">
          <label>
            Target node
            <select
              disabled={locked}
              value={target}
              onChange={(event) => {
                const next = new URLSearchParams(search);
                next.set("node_id", event.target.value);
                setSearch(next);
              }}
            >
              {!nodes.items.some((node) => node.id === target) && (
                <option value={target}>
                  {detail.data ? nodeName(detail.data) : target}
                </option>
              )}
              {nodes.items.map((node) => (
                <option key={node.id} value={node.id}>
                  {nodeName(node)}
                </option>
              ))}
            </select>
          </label>
          <p className="muted">
            Apply or discard this target's draft before choosing another node.
          </p>
          <ErrorNotice error={nodes.error} retry={() => nodes.refetch()} />
          <ErrorNotice error={detail.error} retry={() => detail.refetch()} />
          {nodes.hasNextPage && (
            <button
              disabled={nodes.isFetchingNextPage}
              onClick={() => nodes.fetchNextPage()}
            >
              More node choices
            </button>
          )}
        </section>
      )}
      renderDrift={(value) => <HandleDrift value={value} />}
    />
  );
}
