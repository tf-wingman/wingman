import { useState } from "react";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  ApiError,
  ErrorNotice,
  useConnection,
  useServiceQuery,
} from "@wingman/ui";
import type { Board, Report } from "./models";
import { filtered, words } from "./models";
import { Observed } from "./common";
import { ReportFilters } from "./report-filters";
import { boardDestination, elapsed, reportKeys, utcDate } from "./report-model";
import "./reports.css";

export function ReportsPage() {
  const { api } = useConnection();
  const [search, setSearch] = useSearchParams();
  const cache = useQueryClient();
  const [refresh, setRefresh] = useState(0);
  const query = filtered(search, [...reportKeys, "snapshot"]);
  const result = useQuery({
    queryKey: [api.base, `reports?${query}`, refresh],
    queryFn: ({ signal }) => api.get<Report>(`reports?${query}`, signal),
    placeholderData: keepPreviousData,
  });
  const report = result.data;
  const choices = useServiceQuery<Board>(
    `board?limit=1&snapshot=${report?.snapshot}`,
    !!report,
  );
  function freshSnapshot() {
    const next = filtered(search, reportKeys);
    if (report)
      cache.setQueryData([api.base, `reports?${next}`, refresh + 1], report, {
        updatedAt: 0,
      });
    setSearch(next, { replace: true });
    setRefresh((value) => value + 1);
  }
  const maxDone = Math.max(
    1,
    ...(report?.daily.map((day) => day.done_count) || []),
  );
  const maxStatus = Math.max(
    1,
    ...(report?.status_counts.map((row) => row.count) || []),
  );
  return (
    <div className="page reports-page">
      <div className="page-heading">
        <h1>Reports</h1>
        <button onClick={freshSnapshot} disabled={result.isFetching}>
          Refresh
        </button>
      </div>
      <ErrorNotice
        error={result.error}
        retry={() =>
          result.error instanceof ApiError && result.error.status === 410
            ? freshSnapshot()
            : result.refetch()
        }
        observedAt={result.dataUpdatedAt}
      />
      {!report && result.error && (
        <Link to="/reports">Reset report filters</Link>
      )}
      {!report && result.isLoading && (
        <div className="skeleton" aria-label="Loading reports" />
      )}
      {report && (
        <>
          <ErrorNotice error={choices.error} retry={() => choices.refetch()} />
          {choices.data && (
            <ReportFilters
              choices={choices.data.filter_choices}
              report={report}
            />
          )}
          <p className="report-observed">
            Snapshot · <Observed at={report.as_of} />
            {result.isFetching && " · Refreshing"}
          </p>
          <div className="report-instruments">
            <section aria-label="Done cohort">
              <h2>Tasks reaching Done</h2>
              <strong className="mono">
                {report.cohort_size.toLocaleString()}
              </strong>
              <span>
                {report.from_date} through{" "}
                {new Date(Date.parse(report.until_date) - 86_400_000)
                  .toISOString()
                  .slice(0, 10)}{" "}
                · UTC
              </span>
            </section>
            <section aria-label="Median elapsed time">
              <h2>Median elapsed to Done</h2>
              <strong className="mono">
                {elapsed(report.median_elapsed.value)}
              </strong>
              <span>Creation to Done, including pauses</span>
            </section>
          </div>
          {!report.cohort_size && (
            <p className="empty report-empty">
              No tasks reached Done in this range.
            </p>
          )}
          <div className="report-charts">
            <section aria-label="Daily completions">
              <h2>Daily Done tasks</h2>
              <p className="muted">Distinct tasks · UTC calendar days</p>
              <figure className="done-chart">
                <figcaption className="sr-only">
                  Daily tasks first reaching Done, with links to their exact
                  snapshot
                </figcaption>
                <div
                  className="done-bars"
                  style={{
                    gridTemplateColumns: `repeat(${report.daily.length}, minmax(38px, 1fr))`,
                  }}
                >
                  {report.daily.map((day) => (
                    <Link key={day.date} to={boardDestination(day.drill_down)}>
                      <span className="bar-count mono">
                        {day.done_count.toLocaleString()}{" "}
                      </span>
                      <span className="bar-track" aria-hidden="true">
                        <span
                          className="done-bar"
                          style={{
                            height: `${(day.done_count / maxDone) * 100}%`,
                          }}
                        />
                      </span>
                      <time dateTime={day.date}>{utcDate(day.date)}</time>
                      <span className="sr-only">
                        {" "}
                        · {day.done_count} Done on {day.date}
                      </span>
                    </Link>
                  ))}
                </div>
              </figure>
              <div className="table-wrap">
                <table>
                  <caption>Daily completions table · UTC</caption>
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Done tasks</th>
                      <th>Inspect</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.daily.map((day) => (
                      <tr key={day.date}>
                        <th scope="row">
                          <time dateTime={day.date}>{day.date}</time>
                        </th>
                        <td className="mono">
                          {day.done_count.toLocaleString()}
                        </td>
                        <td>
                          <Link to={boardDestination(day.drill_down)}>
                            View tasks for {day.date}
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section aria-label="Current status distribution">
              <h2>Current Task statuses</h2>
              <p className="muted">
                At snapshot time · independent of completion dates
              </p>
              <div className="status-bars">
                {report.status_counts.map((row) => (
                  <Link key={row.status} to={boardDestination(row.drill_down)}>
                    <span>{words(row.status)} </span>
                    <span className="status-bar-track" aria-hidden="true">
                      <span
                        style={{ width: `${(row.count / maxStatus) * 100}%` }}
                      />
                    </span>
                    <span className="mono">{row.count.toLocaleString()}</span>
                    <span className="sr-only"> tasks</span>
                  </Link>
                ))}
              </div>
              <div className="table-wrap">
                <table>
                  <caption>Current statuses table</caption>
                  <thead>
                    <tr>
                      <th>Status</th>
                      <th>Tasks</th>
                      <th>Inspect</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.status_counts.map((row) => (
                      <tr key={row.status}>
                        <th scope="row">{words(row.status)}</th>
                        <td className="mono">{row.count.toLocaleString()}</td>
                        <td>
                          <Link to={boardDestination(row.drill_down)}>
                            View {words(row.status)} tasks
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
