import { Link, useSearchParams } from "react-router-dom";
import type { Board } from "./models";
import { filtered, label } from "./models";

export function TaskFilters({ choices }: { choices: Board["filter_choices"] }) {
  const [search, setSearch] = useSearchParams();
  const active = filtered(search);
  return (
    <form
      className="formation-filters"
      key={active.toString()}
      onSubmit={(event) => {
        event.preventDefault();
        const next = new URLSearchParams();
        for (const [key, value] of new FormData(event.currentTarget))
          if (String(value).trim()) next.set(key, String(value).trim());
        // A filter change requests a fresh snapshot and drops all lane cursors.
        setSearch(next);
      }}
    >
      {(
        [
          ["project_id", "Project", "All projects", choices.projects],
          ["participant_id", "Participant", "Any agent", choices.participants],
          ["node_id", "Assignment node", "Any node", choices.nodes],
        ] as const
      ).map(([key, title, all, values]) => (
        <label key={key}>
          {title}
          <select
            aria-label={title}
            name={key}
            defaultValue={search.get(key) || ""}
          >
            <option value="">{all}</option>
            {values.map((value) => (
              <option key={value.id} value={value.id}>
                {label(value)}
              </option>
            ))}
            {search.get(key) &&
              !values.some((value) => value.id === search.get(key)) && (
                <option value={search.get(key)!}>{search.get(key)}</option>
              )}
          </select>
        </label>
      ))}
      {(
        [
          ["role", "Role", "Any role", choices.roles],
          ["status", "Exact status", "Any status", choices.statuses],
        ] as const
      ).map(([key, title, all, values]) => (
        <label key={key}>
          {title}
          <select
            aria-label={title}
            name={key}
            defaultValue={search.get(key) || ""}
          >
            <option value="">{all}</option>
            {values.map((value) => (
              <option key={value.code} value={value.code}>
                {value.label}
              </option>
            ))}
          </select>
        </label>
      ))}
      <details
        className="range-filters"
        open={
          active.has("updated_from") ||
          active.has("updated_until") ||
          active.has("done_from") ||
          active.has("done_until")
        }
      >
        <summary>Time range (UTC)</summary>
        <div className="buttons">
          {["updated_from", "updated_until", "done_from", "done_until"].map(
            (key) => (
              <label key={key}>
                {key.startsWith("done") ? "Done" : "Updated"}{" "}
                {key.endsWith("from")
                  ? "from (inclusive)"
                  : "until (exclusive)"}
                <input
                  name={key}
                  defaultValue={search.get(key) || ""}
                  placeholder="2026-12-07T00:00:00Z"
                />
              </label>
            ),
          )}
        </div>
      </details>
      <div className="buttons">
        <button type="submit">Apply filters</button>
        {!!active.size && <Link to="/board">Clear filters</Link>}
      </div>
    </form>
  );
}
