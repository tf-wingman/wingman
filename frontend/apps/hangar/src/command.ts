import { useRef, useState } from "react";
import { ApiError, useConnection, type Api } from "@wingman/ui";

type Input = {
  method: "POST" | "PATCH" | "DELETE";
  path: string;
  body: object;
  etag?: string;
};
type Saved = { api: Api; path: string; options: RequestInit };
type Outcome<T> = { data: T } | { error: Error } | { pending: T };

export function useCommand<T extends object>() {
  const { api } = useConnection();
  const saved = useRef<Saved | null>(null);
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  async function execute(input: Input): Promise<Outcome<T>> {
    setBusy(true);
    setError(null);
    if (!saved.current)
      saved.current = {
        api,
        path: input.path,
        options: {
          method: input.method,
          body: JSON.stringify(input.body),
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": crypto.randomUUID(),
            ...(input.etag ? { "If-Match": input.etag } : {}),
          },
        },
      };
    const request = saved.current;
    try {
      const response = await request.api.request<T & { state?: string }>(
        request.path,
        request.options,
      );
      if (response.data.state === "pending") {
        setUncertain(true);
        setError(
          new Error(
            "The operation is recorded and awaits completion. Retry the same operation to reconcile its outcome.",
          ),
        );
        return { pending: response.data };
      }
      saved.current = null;
      setUncertain(false);
      return { data: response.data };
    } catch (cause) {
      const failure = cause instanceof Error ? cause : new Error(String(cause));
      if (failure instanceof ApiError && failure.status < 500) {
        saved.current = null;
        setUncertain(false);
      } else setUncertain(true);
      setError(failure);
      return { error: failure };
    } finally {
      setBusy(false);
    }
  }
  return { execute, busy, uncertain, error };
}
