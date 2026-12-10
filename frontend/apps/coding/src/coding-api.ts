import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Api, ApiError, type Meta } from "@wingman/ui";
import { draftChange } from "./draft-ids";
import type { Attachment } from "./models";

export function turnInProgress(state?: string) {
  return state === "pending" || state === "running";
}

export function commandKey() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (value) =>
    value.toString(16).padStart(2, "0"),
  ).join("");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

export function post<T>(api: Api, path: string, key: string, body: object) {
  return api.request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": key },
    body: JSON.stringify(body),
  });
}

export function isRejected(error: Error) {
  return error instanceof ApiError && error.status >= 400 && error.status < 500;
}

export function useStoredSubmission<T>(name: string) {
  const [value, setValue] = useState<T | null>(() => {
    try {
      const item = sessionStorage.getItem(name);
      return item ? JSON.parse(item) : null;
    } catch {
      return null;
    }
  });
  const latest = useRef(value);
  function save(update: T | null | ((previous: T | null) => T | null)) {
    const next =
      typeof update === "function"
        ? (update as (previous: T | null) => T | null)(latest.current)
        : update;
    latest.current = next;
    setValue(next);
    try {
      if (next) sessionStorage.setItem(name, JSON.stringify(next));
      else sessionStorage.removeItem(name);
      if (
        name.startsWith("wingman-coding-draft:") ||
        name.startsWith("wingman-coding-pending:")
      ) {
        window.dispatchEvent(new Event(draftChange));
      }
    } catch {
      // The current view can still retry a submission held in memory.
    }
  }
  return [value, save] as const;
}

export function useConfiguredService(
  serviceName: "file_store" | "formation",
  enabled = true,
) {
  const config = window.WINGMAN_CONFIG as
    | (NonNullable<typeof window.WINGMAN_CONFIG> & {
        fileStoreApiBase?: string;
        formationApiBase?: string;
      })
    | undefined;
  const fileStore = serviceName === "file_store";
  const base = fileStore ? config?.fileStoreApiBase : config?.formationApiBase;
  const label = fileStore ? "File Store" : "Formation";
  const service = useQuery({
    queryKey: ["coding-service", serviceName, base],
    enabled: !!base && enabled,
    queryFn: async ({ signal }) => {
      const url = new URL(base!);
      if (
        (url.protocol !== "https:" &&
          !(config?.allowInsecureHttp && url.protocol === "http:")) ||
        url.username ||
        url.password ||
        url.search ||
        url.hash
      ) {
        throw new Error(
          `Configure a ${label} API URL without credentials, a query or a fragment.`,
        );
      }
      const api = new Api(url.href);
      const observed = await api.get<Meta>("meta", signal);
      if (observed.service !== serviceName || observed.api_major !== 1) {
        throw new Error(`The endpoint did not report ${label} API 1.`);
      }
      return api;
    },
  });
  return {
    api: service.data,
    error: service.error,
    retry: service.refetch,
    checking: service.isFetching,
  };
}

export function useAttachmentUpload(
  api: Api | undefined,
  added: (file: Attachment) => void,
) {
  return useMutation({
    mutationFn: (file: File) => upload(api!, file),
    onSuccess: added,
  });
}

async function upload(api: Api, file: File): Promise<Attachment> {
  if (!globalThis.crypto?.subtle)
    throw new Error("File hashing requires a secure browser context.");
  const sha = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  const hash = Array.from(new Uint8Array(sha), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  await api.request(`files/${hash}/content`, {
    method: "PUT",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  });
  return { hash, filename: file.name };
}
