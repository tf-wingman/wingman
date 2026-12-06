import type { DrillDown } from "./models";

export const participantKeys = [
  "project_id",
  "participant_id",
  "role",
  "node_id",
];
export const reportKeys = [...participantKeys, "from_date", "until_date"];

export function boardDestination(filters: DrillDown) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters))
    if (value !== null) query.set(key, value);
  return `/board?${query}`;
}

export function elapsed(seconds: number | null) {
  if (seconds === null) return "—";
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600),
    minutes = Math.floor((total % 3600) / 60),
    remainder = total % 60;
  return [
    hours && `${hours}h`,
    minutes && `${minutes}m`,
    (remainder || (!hours && !minutes)) && `${remainder}s`,
  ]
    .filter(Boolean)
    .join(" ");
}

export function utcDate(value: string) {
  return new Date(value).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}
