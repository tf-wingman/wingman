import { useRef, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useBlocker, useBeforeUnload } from "react-router-dom";
import {
  ApiError,
  useConnection,
  useServiceQuery,
  type Reference,
} from "./api";
import { ConnectionForm, ErrorNotice, ThemePicker } from "./shell";
import { Dialog } from "./dialog";
import {
  confirmReadback,
  sameTarget,
  type Acknowledgement,
  type Config,
  type PendingCommand,
} from "./config-state";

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
  const cache = useQueryClient();
  const target = {
    service,
    id:
      service === "hangar"
        ? nodeTarget?.id || meta?.node?.id || ""
        : meta?.deployment.id || "",
  };
  const path =
    service === "hangar"
      ? `config?node_id=${encodeURIComponent(nodeTarget?.id || meta?.node?.id || "")}`
      : "config";
  const config = useQuery({
    queryKey: [api.base, path, target.id],
    enabled: !!meta,
    queryFn: async ({ signal }) => {
      const response = await api.request<Config>(path, { signal });
      if (!sameTarget(response.data.target, target))
        throw new Error("The service returned Config for a different target");
      if (!response.etag)
        throw new Error("Config response has no revision tag");
      return response;
    },
  });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [error, setError] = useState<Error | null>(null);
  const [success, setSuccess] = useState("");
  const [review, setReview] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [awaitingReadback, setAwaitingReadback] = useState(false);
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
          path,
          target: { ...values.target },
          changes: parsed,
          body: JSON.stringify({
            actor: { kind: "commander" },
            target: values.target,
            changes: parsed,
          }),
          etag: config.data.etag,
          key: crypto.randomUUID(),
        };
      }
      const command = pending.current;
      if (command.acceptedRevision === undefined) {
        const response = await command.api.request<Acknowledgement>("config", {
          method: "PATCH",
          body: command.body,
          headers: {
            "Content-Type": "application/json",
            "If-Match": command.etag,
            "Idempotency-Key": command.key,
          },
        });
        if (!sameTarget(response.data.target, command.target))
          throw new Error(
            "Config acknowledgement belongs to a different target",
          );
        if (
          !Number.isSafeInteger(response.data.revision) ||
          response.data.revision < 1
        )
          throw new Error("Config acknowledgement has no valid revision");
        if (response.data.state === "pending")
          throw new Error(
            "The revision is recorded and awaits application. Retry to read its outcome.",
          );
        command.acceptedRevision = response.data.revision;
        setAwaitingReadback(true);
      }
      const readBack = await command.api.request<Config>(command.path);
      if (!readBack.etag)
        throw new Error("Config readback has no revision tag");
      const message = confirmReadback(command, readBack.data);
      cache.setQueryData(
        [command.api.base, command.path, command.target.id],
        readBack,
      );
      pending.current = null;
      setUncertain(false);
      setAwaitingReadback(false);
      setDraft({});
      setSuccess(message);
    } catch (cause) {
      const failure = cause instanceof Error ? cause : new Error(String(cause));
      if (
        failure instanceof ApiError &&
        failure.status < 500 &&
        pending.current?.acceptedRevision === undefined
      ) {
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
                  {setting.type !== "secret" && (
                    <small>
                      Effective {display(setting.effective)}
                      {setting.pending !== null &&
                        setting.pending !== undefined &&
                        ` · Pending ${display(setting.pending)}`}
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
                {awaitingReadback ? "Retry readback" : "Retry update"}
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
  primaryCode,
  dailyCode,
  dailyColumns,
}: {
  labels: Record<string, string>;
  landing: string;
  primaryCode?: string;
  dailyCode?: string;
  dailyColumns?: string[];
}) {
  const result = useServiceQuery<Commander>("commander");
  const data = result.data;
  const primary =
    data?.metrics.find((metric) => metric.code === primaryCode) ||
    data?.metrics[0];
  const dailyMetric = (day: Commander["daily"][number]) =>
    dailyCode
      ? day.metrics.find((metric) => metric.code === dailyCode)
      : day.metrics[0];
  const columns = dailyColumns || [
    dailyCode || data?.daily[0]?.metrics[0]?.code || "activity",
  ];
  const maximum = Math.max(
    1,
    ...(data?.daily.map((day) => dailyMetric(day)?.value ?? 0) ?? []),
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
  function renderInstrument(metric: Metric, primary = false) {
    const props = {
      className: primary ? "primary-instrument" : undefined,
      style: primary ? { display: "block" } : undefined,
    };
    return metric.drill_down ? (
      <Link key={metric.code} {...props} to={destination(metric)}>
        {instrument(metric)}
      </Link>
    ) : (
      <div key={metric.code} {...props}>
        {instrument(metric)}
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
          {primary && renderInstrument(primary, true)}
          <div className="secondary-instruments">
            {data.metrics
              .filter((metric) => metric.code !== primary?.code)
              .map((metric) => renderInstrument(metric))}
          </div>
          <h2>Last seven UTC days</h2>
          <div className="activity-strip" aria-label="Daily activity chart">
            {data.daily.map((day) => {
              const metric = dailyMetric(day);
              const label = `${day.date}, ${metric?.value ?? "unknown"} ${labels[metric?.code || ""] || "activity"}`;
              const content = (
                <>
                  <span className="mono">
                    {metric?.value == null
                      ? "—"
                      : new Intl.NumberFormat(undefined, {
                          notation: "compact",
                          maximumFractionDigits: 1,
                        }).format(metric.value)}
                  </span>
                  <div
                    className={`activity-bar${metric?.value == null ? " unknown" : ""}`}
                    aria-hidden="true"
                    style={{
                      height: `${Math.max(2, ((metric?.value ?? 0) / maximum) * 70)}px`,
                    }}
                  />
                  <span>{day.date.slice(5)}</span>
                  <span className="sr-only"> · {label}</span>
                </>
              );
              return metric?.drill_down ? (
                <Link
                  key={day.date}
                  className="activity-day"
                  to={destination(metric)}
                >
                  {content}
                </Link>
              ) : (
                <div
                  key={day.date}
                  className="activity-day"
                  role="group"
                  aria-label={label}
                >
                  {content}
                </div>
              );
            })}
          </div>
          <div
            className="table-wrap"
            tabIndex={0}
            role="region"
            aria-label="Daily activity data"
          >
            <table>
              <caption className="sr-only">Daily activity</caption>
              <thead>
                <tr>
                  <th>UTC date</th>
                  {columns.map((code) => (
                    <th key={code} className="numeric">
                      {labels[code] || "Activity"}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.daily.map((day) => (
                  <tr key={day.date}>
                    <td>{day.date}</td>
                    {columns.map((code) => {
                      const metric = day.metrics.find(
                        (item) => item.code === code,
                      );
                      return (
                        <td className="numeric" key={code}>
                          {metric?.value?.toLocaleString() ?? "—"}
                          {dailyColumns && metric && (
                            <small className="metric-coverage">
                              {metric.state}
                              {metric.reporting_count !== null &&
                                ` · ${metric.reporting_count}/${metric.eligible_count} turns reporting`}
                            </small>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
