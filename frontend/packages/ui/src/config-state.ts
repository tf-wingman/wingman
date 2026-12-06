import type { Api } from "./api";

export type Target = { service: string; id: string };
export type Setting = {
  key: string;
  label: string;
  type: string;
  unit?: string | null;
  min?: number | null;
  max?: number | null;
  choices?: string[] | null;
  default?: unknown;
  effective?: unknown;
  pending?: unknown;
  mutable: boolean;
  restart_required: boolean;
  configured?: boolean;
};
export type Config = {
  target: Target;
  revision: number;
  settings: Setting[];
  observed_at: string;
  drift: unknown;
};
export type Acknowledgement = {
  target: Target;
  revision: number;
  state?: string;
};
export type PendingCommand = {
  api: Api;
  path: string;
  body: string;
  etag: string;
  key: string;
  target: Target;
  changes: Record<string, unknown>;
  acceptedRevision?: number;
};

export function sameTarget(actual: Target | undefined, expected: Target) {
  return actual?.service === expected.service && actual?.id === expected.id;
}

function normalized(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(normalized);
  if (value && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([key, item]) => [key, normalized(item)]),
    );
  return value;
}

function equal(actual: unknown, expected: unknown) {
  return (
    JSON.stringify(normalized(actual)) === JSON.stringify(normalized(expected))
  );
}

export function confirmReadback(
  command: Pick<PendingCommand, "target" | "changes" | "acceptedRevision">,
  view: Config,
) {
  if (!sameTarget(view.target, command.target))
    throw new Error(
      "The service returned Config for a different target during readback",
    );
  const accepted = command.acceptedRevision;
  if (
    !accepted ||
    !Number.isSafeInteger(view.revision) ||
    view.revision < accepted
  )
    throw new Error(
      "Configuration was accepted, but its effective revision could not be confirmed",
    );
  let pendingRestart = false;
  const matches = Object.entries(command.changes).every(([key, expected]) => {
    const setting = view.settings.find((value) => value.key === key);
    if (!setting) return false;
    if (equal(setting.effective, expected)) return true;
    if (
      setting.pending !== null &&
      setting.pending !== undefined &&
      equal(setting.pending, expected)
    ) {
      pendingRestart = true;
      return true;
    }
    return false;
  });
  if (!matches && view.revision === accepted)
    throw new Error(
      "Configuration was accepted, but its saved values could not be confirmed",
    );
  if (!matches)
    return `Configuration revision ${accepted} was accepted. Revision ${view.revision} supersedes these values.`;
  return pendingRestart
    ? "Configuration saved and read back; some settings await restart."
    : "Configuration applied and read back.";
}
