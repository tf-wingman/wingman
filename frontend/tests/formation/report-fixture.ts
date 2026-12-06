import type { Report, Status } from "../../apps/formation/src/models";
import type { Record as TaskRecord } from "./fixture";

export function report(
  rows: TaskRecord[],
  snapshot: string,
  asOf: string,
  query: URLSearchParams,
  codes: Status[],
  matches: (row: TaskRecord, filter: URLSearchParams) => boolean,
): Report {
  const day = 86_400_000;
  const until =
    query.get("until_date") ||
    new Date(Date.parse(asOf.slice(0, 10)) + day).toISOString().slice(0, 10);
  const from =
    query.get("from_date") ||
    new Date(Date.parse(until) - 7 * day).toISOString().slice(0, 10);
  if (
    !Number.isFinite(Date.parse(from)) ||
    !Number.isFinite(Date.parse(until)) ||
    from >= until
  )
    throw new Error("until_date must be after from_date");
  const participant = new URLSearchParams();
  for (const key of ["project_id", "participant_id", "role", "node_id"])
    if (query.get(key)) participant.set(key, query.get(key)!);
  const selected = rows.filter((row) => matches(row, participant));
  const cohort = selected.filter(
    (row) =>
      row.first_done_at &&
      row.first_done_at >= from &&
      row.first_done_at < until,
  );
  const durations = cohort
    .map(
      (row) =>
        (Date.parse(row.first_done_at!) - Date.parse(row.created_at)) / 1000,
    )
    .sort((a, b) => a - b);
  const middle = Math.floor(durations.length / 2);
  const median = durations.length
    ? durations.length % 2
      ? durations[middle]
      : (durations[middle - 1] + durations[middle]) / 2
    : null;
  const base = {
    project_id: null,
    participant_id: null,
    role: null,
    node_id: null,
    status: null,
    updated_from: null,
    updated_until: null,
    done_from: null,
    done_until: null,
    ...Object.fromEntries(participant),
    snapshot,
  };
  const daily: Report["daily"] = [];
  for (
    let instant = Date.parse(from);
    instant < Date.parse(until);
    instant += day
  ) {
    const date = new Date(instant).toISOString().slice(0, 10);
    daily.push({
      date,
      done_count: cohort.filter(
        (row) => row.first_done_at!.slice(0, 10) === date,
      ).length,
      drill_down: {
        ...base,
        done_from: new Date(instant).toISOString(),
        done_until: new Date(instant + day).toISOString(),
      },
    });
  }
  return {
    as_of: asOf,
    snapshot,
    from_date: from,
    until_date: until,
    daily,
    cohort_size: cohort.length,
    median_elapsed: { value: median, unit: "seconds" },
    status_counts: codes.map((status) => ({
      status,
      count: selected.filter((row) => row.card.status === status).length,
      drill_down: { ...base, status },
    })),
  };
}
