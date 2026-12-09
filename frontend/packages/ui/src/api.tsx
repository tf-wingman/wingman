import {
  createContext,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";

export type Service = "hangar" | "formation" | "file_store";
export type Reference = { id: string; label: string | null };
export type Page<T> = {
  items: T[];
  next_cursor: string | null;
  as_of: string;
  snapshot: string;
};
export type Meta = {
  service: Service;
  api_major: number;
  deployment: Reference;
  node: Reference | null;
  public_web_bases: Record<Service, string | null>;
};

declare global {
  interface Window {
    WINGMAN_CONFIG?: { apiBase?: string; allowInsecureHttp?: boolean };
  }
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public body: {
      code: string;
      message: string;
      fields?: { path: string; reason: string }[];
      current_revision?: number;
      blockers?: { kind: string; id: string; label: string | null }[];
    },
  ) {
    super(body.message);
  }
}

export class Api {
  constructor(public readonly base: string) {}

  async request<T>(
    path: string,
    options: RequestInit = {},
  ): Promise<{ data: T; etag: string | null }> {
    const response = await fetch(
      `${this.base.replace(/\/$/, "")}/${path.replace(/^\//, "")}`,
      options,
    );
    if (!response.ok) {
      let body;
      try {
        body = await response.json();
      } catch {
        body = {
          code: "http_error",
          message: `Service returned HTTP ${response.status}`,
        };
      }
      throw new ApiError(response.status, body);
    }
    return { data: await response.json(), etag: response.headers.get("ETag") };
  }

  async get<T>(path: string, signal?: AbortSignal): Promise<T> {
    return (await this.request<T>(path, { signal })).data;
  }

  url(path: string): string {
    return `${this.base.replace(/\/$/, "")}/${path.replace(/^\//, "")}`;
  }
}

type Connection = {
  service: Service;
  preferences: string;
  api: Api;
  meta: Meta | undefined;
  endpoint: string;
  error: Error | null;
  connecting: boolean;
  connect: (endpoint: string) => void;
};
const ConnectionContext = createContext<Connection | null>(null);

export function useConnection(): Connection {
  const connection = useContext(ConnectionContext);
  if (!connection) throw new Error("Missing service connection provider");
  return connection;
}

export function useServiceQuery<T>(path: string, enabled = true) {
  const { api, meta } = useConnection();
  return useQuery({
    queryKey: [api.base, path],
    queryFn: ({ signal }) => api.get<T>(path, signal),
    enabled: !!meta && enabled,
  });
}

function Connected({
  service,
  preferences,
  children,
}: {
  service: Service;
  preferences: string;
  children: ReactNode;
}) {
  const [endpoint, setEndpoint] = useState(
    () =>
      localStorage.getItem(`wingman-${preferences}-endpoint`) ||
      window.WINGMAN_CONFIG?.apiBase ||
      "",
  );
  const [attempt, setAttempt] = useState(0);
  const api = useMemo(() => new Api(endpoint), [endpoint]);
  const meta = useQuery({
    queryKey: ["meta", service, endpoint, attempt],
    enabled: !!endpoint,
    queryFn: async ({ signal }) => {
      const url = new URL(endpoint);
      const allowed =
        url.protocol === "https:" ||
        (url.protocol === "http:" &&
          window.WINGMAN_CONFIG?.allowInsecureHttp === true);
      if (!allowed || url.username || url.password || url.search || url.hash)
        throw new Error(
          window.WINGMAN_CONFIG?.allowInsecureHttp === true
            ? "Enter an HTTP or HTTPS API URL without credentials, query or fragment"
            : "Enter an HTTPS API URL without credentials, query or fragment",
        );
      const observed = await api.get<Meta>("meta", signal);
      if (observed.service !== service || observed.api_major !== 1) {
        throw new Error(
          `${endpoint} expects ${service} API 1. The service reports ${observed.service} API ${observed.api_major}.`,
        );
      }
      return observed;
    },
  });
  const connect = (value: string) => {
    const normalized = value.trim().replace(/\/$/, "");
    setEndpoint(normalized);
    setAttempt((value) => value + 1);
    localStorage.setItem(`wingman-${preferences}-endpoint`, normalized);
  };
  return (
    <ConnectionContext.Provider
      value={{
        service,
        preferences,
        api,
        meta: meta.data,
        endpoint,
        error: meta.error,
        connecting: meta.isFetching,
        connect,
      }}
    >
      {children}
    </ConnectionContext.Provider>
  );
}

export function ServiceProvider({
  service,
  preferences = service,
  children,
}: {
  service: Service;
  preferences?: string;
  children: ReactNode;
}) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: false,
            staleTime: 5000,
            gcTime: 300000,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <Connected service={service} preferences={preferences}>
        {children}
      </Connected>
    </QueryClientProvider>
  );
}
