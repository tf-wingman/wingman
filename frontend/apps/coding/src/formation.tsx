import { useMutation, useQuery } from "@tanstack/react-query";
import { type Api, ApiError, type Page, useConnection } from "@wingman/ui";
import {
  commandKey,
  isRejected,
  post,
  useStoredSubmission,
} from "./coding-api";

export const commander = { kind: "commander" };

type Input = { path: string; body: object };
type Command = Input & { key: string };

export function useFormationWrite<T>(
  api: Api,
  scope: string,
  accepts: (receipt: T) => boolean,
  settled: (receipt: T | null, submission: Command) => void,
  refresh?: () => void,
) {
  const [pending, save] = useStoredSubmission<Command>(
    `wingman-coding-formation:${api.base}/${scope}`,
  );
  const mutation = useMutation({
    mutationFn: async ({ path, body, key }: Command) => {
      const { data } = await post<T>(api, path, key, body);
      if (!accepts(data))
        throw new Error("Formation returned a receipt for another target.");
      return data;
    },
    onSuccess: (data, submission) => {
      save(null);
      settled(data, submission);
      refresh?.();
    },
    onError: (error, submission) => {
      if (isRejected(error)) {
        save(null);
        settled(null, submission);
      }
      refresh?.();
    },
  });
  return {
    pending,
    busy: mutation.isPending,
    error: mutation.error,
    receipt: mutation.data,
    send(input: Input) {
      if (pending || mutation.isPending) return;
      const next = { ...input, key: commandKey() };
      save(next);
      mutation.mutate(next);
    },
    retry() {
      if (pending && !mutation.isPending) mutation.mutate(pending);
    },
  };
}

export function useFormationPage<T>(
  api: Api,
  path: string,
  cursor: string | null,
  enabled = true,
) {
  const query = new URLSearchParams({ limit: "30" });
  if (cursor) query.set("cursor", cursor);
  return useQuery({
    queryKey: [api.base, path, cursor],
    enabled,
    queryFn: ({ signal }) => api.get<Page<T>>(`${path}?${query}`, signal),
  });
}

export function pageExpired(error: Error | null) {
  return error instanceof ApiError && error.status === 410;
}

export function FormationLink({
  kind,
  id,
  children,
}: {
  kind: "projects" | "tasks";
  id: string;
  children: React.ReactNode;
}) {
  const { meta } = useConnection();
  const base = meta?.public_web_bases.formation?.replace(/\/$/, "");
  return base ? (
    <a href={`${base}/${kind}/${encodeURIComponent(id)}`}>{children}</a>
  ) : (
    <span>{children}</span>
  );
}
