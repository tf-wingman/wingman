import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Api, ApiError, type Meta } from "@wingman/ui";
import type { Attachment } from "./models";

export function turnInProgress(state?: string) {
  return state === "pending" || state === "running";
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
  function save(next: T | null) {
    setValue(next);
    try {
      if (next) sessionStorage.setItem(name, JSON.stringify(next));
      else sessionStorage.removeItem(name);
    } catch {
      // The current view can still retry a submission held in memory.
    }
  }
  return [value, save] as const;
}

export function useFileStore() {
  const config = window.WINGMAN_CONFIG as
    | (NonNullable<typeof window.WINGMAN_CONFIG> & {
        fileStoreApiBase?: string;
      })
    | undefined;
  const base = config?.fileStoreApiBase;
  const service = useQuery({
    queryKey: ["coding-file-store", base],
    enabled: !!base,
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
          "Configure a File Store API URL without credentials, a query or a fragment.",
        );
      }
      const api = new Api(url.href);
      const observed = await api.get<Meta>("meta", signal);
      if (observed.service !== "file_store" || observed.api_major !== 1) {
        throw new Error("The endpoint did not report File Store API 1.");
      }
      return api;
    },
  });
  return { api: service.data, error: service.error, retry: service.refetch };
}

export async function upload(api: Api, file: File): Promise<Attachment> {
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
