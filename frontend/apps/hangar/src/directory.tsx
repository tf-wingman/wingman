import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import {
  ApiError,
  useConnection,
  useServiceQuery,
  type Page,
} from "@wingman/ui";
import { words } from "./models";

export function Status({ value }: { value: string }) {
  return (
    <span
      className={`status ${["offline", "uncertain", "ended"].includes(value) ? "unavailable" : ["stale", "never_seen", "provisioning", "paused"].includes(value) ? "unknown" : ""}`}
    >
      {words(value)}
    </span>
  );
}

export function Observed({ at }: { at: string | null }) {
  return at ? (
    <time dateTime={at}>{new Date(at).toLocaleString()}</time>
  ) : (
    <>Never seen</>
  );
}

export function useDirectory<T extends Page<unknown>>(
  resource: string,
  filters: string[] = [],
) {
  const [search, setSearch] = useSearchParams();
  const { api } = useConnection();
  const cache = useQueryClient();
  const location = useLocation();
  const query = new URLSearchParams({ limit: "50" });
  for (const key of [...filters, "cursor"]) {
    const value = search.get(key);
    if (value) query.set(key, value);
  }
  const result = useServiceQuery<T>(`${resource}?${query}`);
  const previous: (string | null)[] = location.state?.previousCursors || [];

  function move(cursor: string | null, history: (string | null)[]) {
    const next = new URLSearchParams(search);
    if (cursor) next.set("cursor", cursor);
    else next.delete("cursor");
    setSearch(next, { state: { previousCursors: history } });
  }

  async function retry() {
    if (result.error instanceof ApiError && result.error.status === 410) {
      await cache.invalidateQueries({ queryKey: [api.base] });
      move(null, []);
    } else await result.refetch();
  }

  const controls = result.data && (
    <div className="pagination">
      <span>
        {result.data.items.length} on this page ·{" "}
        <Observed at={result.data.as_of} />
      </span>
      <div className="buttons">
        {!!previous.length && (
          <button
            onClick={() => {
              const history = [...previous];
              move(history.pop() || null, history);
            }}
          >
            Previous page
          </button>
        )}
        {!!search.get("cursor") && !previous.length && (
          <button onClick={() => move(null, [])}>First page</button>
        )}
        {result.data.next_cursor && (
          <button
            onClick={() =>
              move(result.data!.next_cursor, [
                ...previous,
                search.get("cursor"),
              ])
            }
          >
            Next page
          </button>
        )}
      </div>
    </div>
  );
  return { result, search, setSearch, location, retry, controls };
}
