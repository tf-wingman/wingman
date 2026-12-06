import { useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useBlocker, useBeforeUnload } from "react-router-dom";
import {
  ApiError,
  useConnection,
  useServiceQuery,
  type Reference,
  type Api,
} from "./api";
import { ConnectionForm, ErrorNotice, ThemePicker } from "./shell";
import { Dialog } from "./dialog";

type Setting = {
  key: string;
  label: string;
  type: string;
  unit: string | null;
  min: number | null;
  max: number | null;
  choices: string[] | null;
  default: unknown;
  effective: unknown;
  pending: unknown;
  mutable: boolean;
  restart_required: boolean;
  configured?: boolean;
};
type Config = {
  target: { service: string; id: string };
  revision: number;
  settings: Setting[];
  observed_at: string;
  drift: unknown;
};
type PendingCommand = { api: Api; body: string; etag: string; key: string };

function display(value: unknown): string {
  if (value === null || value === undefined) return "—";
  return typeof value === "object"
    ? JSON.stringify(value, null, 2)
    : String(value);
}

export function ConfigPage({
  nodeTarget,
  renderTarget,
  renderDrift,
}: {
  nodeTarget?: Reference;
  renderTarget?: (locked: boolean) => ReactNode;
  renderDrift?: (value: unknown) => ReactNode;
} = {}) {
  const { api, meta, service, endpoint } = useConnection();
  const path =
    service === "hangar"
      ? `config?node_id=${encodeURIComponent(nodeTarget?.id || meta?.node?.id || "")}`
      : "config";
  const config = useQuery({
    queryKey: [api.base, path],
    enabled: !!meta,
    queryFn: async ({ signal }) => {
      const response = await api.request<Config>(path, { signal });
      if (nodeTarget && response.data.target.id !== nodeTarget.id)
        throw new Error("The service returned Config for a different node");
      return response;
    },
  });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [error, setError] = useState<Error | null>(null);
  const [success, setSuccess] = useState("");
  const [review, setReview] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const pending = useRef<PendingCommand | null>(null);
  const values = config.data?.data;
  const changes = Object.entries(draft).filter(([key, value]) => {
    const setting = values?.settings.find((item) => item.key === key);
    return setting && display(setting.pending ?? setting.effective) !== value;
  });
  const locked = saving || uncertain || !!changes.length;
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      locked &&
      (currentLocation.pathname !== nextLocation.pathname ||
        currentLocation.search !== nextLocation.search),
  );
  useBeforeUnload((event) => {
    if (locked) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  async function apply() {
    if (!values || !config.data?.etag) return;
    setError(null);
    setSuccess("");
    setSaving(true);
    setReview(false);
    try {
      if (!pending.current) {
        const parsed: Record<string, unknown> = {};
        for (const [key, value] of changes) {
          const setting = values.settings.find((item) => item.key === key)!;
          parsed[key] =
            setting.type === "object"
              ? JSON.parse(value)
              : setting.type === "boolean"
                ? value === "true"
                : ["integer", "number"].includes(setting.type)
                  ? Number(value)
                  : value;
        }
        pending.current = {
          api,
          body: JSON.stringify({
            actor: { kind: "commander" },
            target: values.target,
            changes: parsed,
          }),
          etag: config.data.etag,
          key: crypto.randomUUID(),
        };
      }
      const response = await pending.current.api.request<{
        state?: string;
        revision: number;
      }>("config", {
        method: "PATCH",
        body: pending.current.body,
        headers: {
          "Content-Type": "application/json",
          "If-Match": pending.current.etag,
          "Idempotency-Key": pending.current.key,
        },
      });
      if (response.data.state === "pending") {
        setUncertain(true);
        throw new Error(
          "The revision is recorded and awaits application. Retry to read its outcome.",
        );
      }
      pending.current = null;
      setUncertain(false);
      setDraft({});
      const readBack = await config.refetch({ throwOnError: true });
      if (
        !readBack.data ||
        readBack.data.data.revision < response.data.revision
      )
        throw new Error(
          "Configuration was accepted, but its effective revision could not be confirmed",
        );
      setSuccess("Configuration applied and read back.");
    } catch (cause) {
      const failure = cause instanceof Error ? cause : new Error(String(cause));
      if (failure instanceof ApiError && failure.status < 500) {
        pending.current = null;
        setUncertain(false);
        if (failure.status === 412) await config.refetch();
      } else if (pending.current) setUncertain(true);
      setError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="page form-page">
      <div className="page-heading">
        <h1>Config</h1>
      </div>
      <h2>Connection</h2>
      <p className="mono muted">{endpoint}</p>
      <ConnectionForm disabled={locked} />
      <section className="form-section">
        <h2>Appearance</h2>
        <ThemePicker />
      </section>
      {renderTarget?.(locked)}
      <ErrorNotice error={config.error} retry={() => config.refetch()} />
      {values && renderDrift?.(values.drift)}
      {values && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            setReview(true);
          }}
        >
          <section className="form-section">
            <h2>
              {nodeTarget?.label || meta?.deployment.label} · Revision{" "}
              {values.revision}
            </h2>
            <p className="mono muted">{values.target.id}</p>
            {values.settings.map((setting) => (
              <div key={setting.key} className="setting">
                <div className="setting-label">
                  <label htmlFor={`setting-${setting.key}`}>
                    {setting.label}
                    {setting.unit ? ` (${setting.unit})` : ""}
                  </label>
                  {setting.type !== "secret" && (
                    <small>
                      Default {display(setting.default)}
                      {setting.restart_required ? " · Restart required" : ""}
                    </small>
                  )}
                  {setting.pending !== null &&
                    setting.pending !== undefined && (
                      <small>
                        Effective {display(setting.effective)} · Pending{" "}
                        {display(setting.pending)}
                      </small>
                    )}
                </div>
                <div className="setting-value">
                  {!setting.mutable ? (
                    <output id={`setting-${setting.key}`}>
                      {setting.type === "secret"
                        ? setting.configured
                          ? "Configured"
                          : "Unset"
                        : display(setting.effective)}
                    </output>
                  ) : setting.type === "object" ? (
                    <textarea
                      id={`setting-${setting.key}`}
                      disabled={saving || uncertain}
                      value={
                        draft[setting.key] ??
                        display(setting.pending ?? setting.effective)
                      }
                      onChange={(event) =>
                        setDraft({
                          ...draft,
                          [setting.key]: event.target.value,
                        })
                      }
                    />
                  ) : (
                    <input
                      id={`setting-${setting.key}`}
                      disabled={saving || uncertain}
                      type={
                        ["integer", "number"].includes(setting.type)
                          ? "number"
                          : "text"
                      }
                      min={setting.min ?? undefined}
                      max={setting.max ?? undefined}
                      value={
                        draft[setting.key] ??
                        display(setting.pending ?? setting.effective)
                      }
                      onChange={(event) =>
                        setDraft({
                          ...draft,
                          [setting.key]: event.target.value,
                        })
                      }
                    />
                  )}
                  {error instanceof ApiError &&
                    error.body.fields
                      ?.filter((field) => field.path.endsWith(setting.key))
                      .map((field) => (
                        <span className="error" key={field.path}>
                          {field.reason}
                        </span>
                      ))}
                </div>
              </div>
            ))}
          </section>
          <div className="form-actions">
            <button
              className="primary"
              type="submit"
              disabled={!changes.length || saving || uncertain}
            >
              Review changes
            </button>
            <button
              type="button"
              disabled={saving || uncertain}
              onClick={() => {
                setDraft({});
                setError(null);
              }}
            >
              Discard
            </button>
            {uncertain && (
              <button type="button" disabled={saving} onClick={apply}>
                Retry update
              </button>
            )}
          </div>
        </form>
      )}
      {error && (
        <p className="error" role="alert">
          {error.message}
        </p>
      )}
      {success && (
        <p className="success" role="status">
          {success}
        </p>
      )}
      {review && values && blocker.state !== "blocked" && (
        <Dialog title="Apply configuration" close={() => setReview(false)}>
          <p>
            {nodeTarget?.label || meta?.deployment.label} ·{" "}
            {values.target.service}
          </p>
          <p className="mono">{values.target.id}</p>
          <dl>
            {changes.map(([key, value]) => (
              <div key={key}>
                <dt>
                  {values.settings.find((item) => item.key === key)?.label}
                </dt>
                <dd className="mono">{value}</dd>
              </div>
            ))}
          </dl>
          <div className="dialog-actions">
            <button onClick={() => setReview(false)}>Back</button>
            <button className="primary" onClick={apply}>
              Apply
            </button>
          </div>
        </Dialog>
      )}
      {blocker.state === "blocked" && (
        <Dialog
          title={
            saving || uncertain
              ? "Finish configuration update"
              : "Discard configuration draft?"
          }
          close={() => blocker.reset()}
        >
          <p>
            {saving || uncertain
              ? "Confirm the pending update's outcome before leaving this target."
              : "This draft belongs to the current target. Leave and discard its unsaved changes?"}
          </p>
          <div className="dialog-actions">
            <button onClick={() => blocker.reset()}>Keep editing</button>
            {!saving && !uncertain && (
              <button
                onClick={() => {
                  setDraft({});
                  setReview(false);
                  blocker.proceed();
                }}
              >
                Discard and leave
              </button>
            )}
          </div>
        </Dialog>
      )}
    </div>
  );
}

type Metric = {
  code: string;
  value: number | null;
  unit: string;
  state: string;
  reporting_count: number | null;
  eligible_count: number | null;
  drill_down: { route?: string; query?: Record<string, string> } | null;
};
type Commander = {
  deployment: Reference;
  as_of: string;
  metrics: Metric[];
  daily: { date: string; metrics: Metric[] }[];
};

export function CommanderPage({
  labels,
  landing,
}: {
  labels: Record<string, string>;
  landing: string;
}) {
  const result = useServiceQuery<Commander>("commander");
  const data = result.data;
  const maximum = Math.max(
    1,
    ...(data?.daily.map((day) => day.metrics[0]?.value ?? 0) ?? []),
  );
  function destination(metric: Metric) {
    const path = metric.drill_down?.route || landing;
    const query = new URLSearchParams(metric.drill_down?.query || {});
    return query.size ? `${path}?${query}` : path;
  }
  function instrument(metric: Metric) {
    return (
      <div key={metric.code}>
        <div className="metric-label">{labels[metric.code] || metric.code}</div>
        <div className="metric-value">
          {metric.value === null ? "—" : metric.value.toLocaleString()}
        </div>
        <span className="muted">
          {metric.unit}
          {metric.state !== "measured" ? ` · ${metric.state}` : ""}
          {metric.reporting_count !== null
            ? ` · ${metric.reporting_count}/${metric.eligible_count} turns reporting`
            : ""}
        </span>
      </div>
    );
  }
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Commander</h1>
        <button onClick={() => result.refetch()}>Refresh</button>
      </div>
      <ErrorNotice
        error={result.error}
        retry={() => result.refetch()}
        observedAt={result.dataUpdatedAt}
      />
      {!data ? (
        <div className="skeleton" aria-label="Loading Commander" />
      ) : (
        <section className="commander-panel">
          <div className="call-sign">
            <strong>{data.deployment.label}</strong>
            <span>Observed {new Date(data.as_of).toLocaleString()}</span>
          </div>
          {data.metrics[0] && (
            <Link
              className="primary-instrument"
              style={{ display: "block" }}
              to={destination(data.metrics[0])}
            >
              {instrument(data.metrics[0])}
            </Link>
          )}
          <div className="secondary-instruments">
            {data.metrics.slice(1).map((metric) => (
              <Link key={metric.code} to={destination(metric)}>
                {instrument(metric)}
              </Link>
            ))}
          </div>
          <h2>Last seven UTC days</h2>
          <div className="activity-strip" aria-label="Daily activity chart">
            {data.daily.map((day) => (
              <Link
                key={day.date}
                className="activity-day"
                to={day.metrics[0] ? destination(day.metrics[0]) : landing}
                aria-label={`${day.date}, ${day.metrics[0]?.value ?? "unknown"} ${labels[day.metrics[0]?.code] || "activity"}`}
              >
                <span className="mono">{day.metrics[0]?.value ?? "—"}</span>
                <div
                  className="activity-bar"
                  aria-hidden="true"
                  style={{
                    height: `${Math.max(2, ((day.metrics[0]?.value ?? 0) / maximum) * 70)}px`,
                  }}
                />
                <span>{day.date.slice(5)}</span>
              </Link>
            ))}
          </div>
          <table>
            <caption className="sr-only">Daily activity</caption>
            <thead>
              <tr>
                <th>UTC date</th>
                <th className="numeric">
                  {labels[data.daily[0]?.metrics[0]?.code] || "Activity"}
                </th>
              </tr>
            </thead>
            <tbody>
              {data.daily.map((day) => (
                <tr key={day.date}>
                  <td>{day.date}</td>
                  <td className="numeric">{day.metrics[0]?.value ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
