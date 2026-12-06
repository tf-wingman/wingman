import { useState } from "react";
import {
  ApiError,
  Dialog,
  ErrorNotice,
  useServiceQuery,
  type Page,
} from "@wingman/ui";
import { useCommand } from "./command";
import { CommandNotice } from "./command-notice";
import { Observed, Status } from "./directory";
import type { Removal } from "./membership";
import {
  nodeName,
  type NodeRecord,
  type NodePage,
  type InstanceRecord,
} from "./models";

type Result =
  Removal | { state: "pending"; operation_id: string; node_id: string };

export function RemoveNodeDialog({
  node,
  close,
  changed,
}: {
  node: NodeRecord;
  close: () => void;
  changed: () => void;
}) {
  const [cursor, setCursor] = useState<string | null>(null);
  const query = new URLSearchParams({ node_id: node.id, limit: "50" });
  if (cursor) query.set("cursor", cursor);
  const instances = useServiceQuery<Page<InstanceRecord>>(`instances?${query}`);
  const membership = useServiceQuery<NodePage>("nodes?limit=1");
  const command = useCommand<Result>();
  const locked = command.busy || command.uncertain;
  const conflict =
    command.error instanceof ApiError && command.error.status === 412;

  async function remove() {
    if (!membership.data || node.role === "main" || node.retired_at) return;
    const outcome = await command.execute({
      method: "DELETE",
      path: `nodes/${node.id}`,
      etag: membership.data.membership_etag,
      body: { actor: { kind: "commander" } },
    });
    if ("data" in outcome) {
      changed();
      close();
    }
  }

  return (
    <Dialog
      title="Remove node membership"
      close={() => {
        if (!locked) close();
      }}
    >
      <p>
        Remove <strong>{nodeName(node)}</strong> from this cluster?
      </p>
      <p className="mono">{node.id}</p>
      <p>SSH port: {node.ssh.port}</p>
      <p>
        Last observed: <Observed at={node.observed_at} />
      </p>
      <p>
        {node.coordinator
          ? `Its idle Coordinator (${node.coordinator.label || node.coordinator.id}) will also be retired.`
          : "No Coordinator is recorded on this node."}{" "}
        Historical instances and Conversations remain available.
      </p>
      <section className="membership-result" aria-label="Hosted instances">
        <h3>Hosted instances</h3>
        <ErrorNotice
          error={instances.error}
          retry={() => instances.refetch()}
        />
        {instances.isLoading && <p>Loading instances…</p>}
        {instances.data && (
          <>
            {!instances.data.items.length ? (
              <p>No instances on this page.</p>
            ) : (
              <ul>
                {instances.data.items.map((instance) => (
                  <li key={instance.id}>
                    {instance.label} · <Status value={instance.status} />
                  </li>
                ))}
              </ul>
            )}
            {instances.data.next_cursor && (
              <button onClick={() => setCursor(instances.data!.next_cursor)}>
                Next instances
              </button>
            )}
            {cursor && (
              <button onClick={() => setCursor(null)}>First instances</button>
            )}
          </>
        )}
      </section>
      {!!node.blockers.length && (
        <div role="alert">
          <p>Blocking references</p>
          <ul>
            {node.blockers.map((blocker, index) => (
              <li key={index}>
                {blocker.kind}: {blocker.label || blocker.id}
              </li>
            ))}
          </ul>
        </div>
      )}
      <ErrorNotice
        error={membership.error}
        retry={() => membership.refetch()}
      />
      <CommandNotice error={command.error} />
      {membership.data && (
        <p className="muted">
          Membership revision {membership.data.membership_revision}
        </p>
      )}
      <div className="dialog-actions">
        <button disabled={locked} onClick={close}>
          Cancel
        </button>
        {conflict && (
          <button
            disabled={membership.isFetching}
            onClick={() => membership.refetch()}
          >
            Refresh membership
          </button>
        )}
        <button
          className="danger"
          disabled={
            command.busy ||
            !membership.data ||
            !instances.data ||
            node.role === "main" ||
            !!node.retired_at ||
            !!node.blockers.length
          }
          onClick={() => void remove()}
        >
          {command.uncertain ? "Retry removal" : "Remove membership"}
        </button>
      </div>
    </Dialog>
  );
}
