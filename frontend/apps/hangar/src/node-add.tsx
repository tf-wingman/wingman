import { useState } from "react";
import {
  ApiError,
  CopyValue,
  Dialog,
  ErrorNotice,
  useServiceQuery,
} from "@wingman/ui";
import { useCommand } from "./command";
import { CommandNotice } from "./command-notice";
import type { Probe, Target } from "./membership";
import type { NodePage, NodeRecord } from "./models";

export function AddNodeDialog({
  close,
  changed,
}: {
  close: () => void;
  changed: () => void;
}) {
  const [target, setTarget] = useState<Target>({
    user: "",
    host: "",
    port: "22",
    identity_ref: "",
    https_base: "",
  });
  const [probe, setProbe] = useState<Probe | null>(null);
  const verification = useCommand<Probe>();
  const addition = useCommand<NodeRecord>();
  const membership = useServiceQuery<NodePage>("nodes?limit=1");
  const busy = verification.busy || addition.busy;
  const locked = busy || verification.uncertain || addition.uncertain;
  const conflict =
    addition.error instanceof ApiError && addition.error.status === 412;

  async function verify(approved?: string) {
    if (busy || addition.uncertain) return;
    const outcome = await verification.execute({
      method: "POST",
      path: "node-probes",
      body: {
        actor: { kind: "commander" },
        ...target,
        port: Number(target.port),
        ...(approved ? { approved_fingerprint: approved } : {}),
      },
    });
    if ("data" in outcome) setProbe(outcome.data);
  }

  async function add() {
    if (probe?.state !== "verified" || !membership.data) return;
    const outcome = await addition.execute({
      method: "POST",
      path: "nodes",
      etag: membership.data.membership_etag,
      body: { actor: { kind: "commander" }, probe_id: probe.probe_id },
    });
    if ("data" in outcome) {
      changed();
      close();
    }
  }

  return (
    <Dialog
      title="Add a Secondary node"
      close={() => {
        if (!locked) close();
      }}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void verify();
        }}
      >
        <fieldset disabled={locked} className="membership-fields">
          {(
            [
              ["user", "SSH username"],
              ["host", "SSH hostname"],
              ["port", "SSH port"],
              ["identity_ref", "SSH identity reference"],
              ["https_base", "Hangar HTTPS API base"],
            ] as const
          ).map(([key, label]) => (
            <label key={key}>
              {label}
              <input
                required
                type={
                  key === "port"
                    ? "number"
                    : key === "https_base"
                      ? "url"
                      : "text"
                }
                min={key === "port" ? 1 : undefined}
                max={key === "port" ? 65535 : undefined}
                value={target[key]}
                onChange={(event) => {
                  setTarget({ ...target, [key]: event.target.value });
                  setProbe(null);
                }}
              />
            </label>
          ))}
        </fieldset>
        <p className="muted">
          The SSH identity must already be configured on the connected Hangar.
        </p>
        <CommandNotice error={verification.error} />
        {!probe && (
          <button type="submit" disabled={busy || addition.uncertain}>
            {verification.uncertain
              ? "Retry verification"
              : "Verify installation"}
          </button>
        )}
      </form>
      {probe && (
        <section className="membership-result" aria-label="SSH verification">
          <p>SSH host fingerprint</p>
          <CopyValue value={probe.fingerprint} />
          {probe.state === "confirmation_required" ? (
            <>
              <p>
                Confirm this fingerprint for{" "}
                <strong>
                  {target.user}@{target.host}:{target.port}
                </strong>
                .
              </p>
              <button disabled={busy} onClick={() => verify(probe.fingerprint)}>
                {verification.uncertain
                  ? "Retry verification"
                  : "Approve fingerprint and verify"}
              </button>
            </>
          ) : (
            <>
              <h3>
                {probe.node_identity.user}@{probe.node_identity.host}
              </h3>
              <CopyValue value={probe.node_identity.id} />
              <dl>
                <div>
                  <dt>Cluster</dt>
                  <dd className="mono">{probe.cluster_id}</dd>
                </div>
                <div>
                  <dt>API major</dt>
                  <dd>{probe.api_major}</dd>
                </div>
                <div>
                  <dt>Installation</dt>
                  <dd>Installed · HTTPS reachable</dd>
                </div>
                <div>
                  <dt>Probe expires</dt>
                  <dd>
                    <time dateTime={probe.expires_at}>
                      {new Date(probe.expires_at).toLocaleString()}
                    </time>
                  </dd>
                </div>
              </dl>
              <button
                disabled={locked}
                onClick={() => {
                  setProbe(null);
                }}
              >
                Verify again
              </button>
            </>
          )}
        </section>
      )}
      <ErrorNotice
        error={membership.error}
        retry={() => membership.refetch()}
      />
      <CommandNotice error={addition.error} />
      {membership.data && (
        <p className="muted">
          Membership revision {membership.data.membership_revision}
        </p>
      )}
      <div className="dialog-actions">
        <button disabled={locked} onClick={close}>
          Cancel
        </button>
        {probe?.state === "verified" &&
          (conflict ? (
            <button
              disabled={membership.isFetching}
              onClick={() => membership.refetch()}
            >
              Refresh membership
            </button>
          ) : null)}
        {probe?.state === "verified" && (
          <button
            className="primary"
            disabled={busy || verification.uncertain || !membership.data}
            onClick={() => void add()}
          >
            {addition.uncertain ? "Retry adding node" : "Add node"}
          </button>
        )}
      </div>
    </Dialog>
  );
}
