import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { Board, Report } from "./models";
import { filtered } from "./models";
import { reportKeys } from "./report-model";

export function ReportFilters({
  choices,
  report,
}: {
  choices: Board["filter_choices"];
  report: Report;
}) {
  const [search, setSearch] = useSearchParams();
  const [error, setError] = useState("");
  return (
    <form
      className="formation-filters report-filters"
      key={`${filtered(search, reportKeys)}:${report.from_date}:${report.until_date}`}
      onSubmit={(event) => {
        event.preventDefault();
        const next = new URLSearchParams();
        for (const [key, value] of new FormData(event.currentTarget))
          if (String(value)) next.set(key, String(value));
        if (next.get("from_date")! >= next.get("until_date")!) {
          setError("Choose an end date after the start date.");
          return;
        }
        setError("");
        setSearch(next, { state: {} });
      }}
    >
      {(
        [
          ["project_id", "Project", "All projects", choices.projects],
          ["participant_id", "Participant", "Any agent", choices.participants],
          ["role", "Role", "Any role", choices.roles],
          ["node_id", "Assignment node", "Any node", choices.nodes],
        ] as const
      ).map(([key, title, all, options]) => (
        <label key={key}>
          {title}
          <select
            name={key}
            aria-label={title}
            defaultValue={search.get(key) || ""}
          >
            <option value="">{all}</option>
            {options.map((value) => {
              const code = "id" in value ? value.id : value.code;
              return (
                <option key={code} value={code}>
                  {value.label || code}
                </option>
              );
            })}
            {search.get(key) &&
              !options.some(
                (value) =>
                  ("id" in value ? value.id : value.code) === search.get(key),
              ) && <option value={search.get(key)!}>{search.get(key)}</option>}
          </select>
        </label>
      ))}
      <label>
        From (UTC, inclusive)
        <input
          type="date"
          name="from_date"
          defaultValue={search.get("from_date") || report.from_date}
          required
        />
      </label>
      <label>
        Until (UTC, exclusive)
        <input
          type="date"
          name="until_date"
          defaultValue={search.get("until_date") || report.until_date}
          required
        />
      </label>
      <div className="buttons">
        <button type="submit">Apply report filters</button>
        <Link to="/reports">Reset filters</Link>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
