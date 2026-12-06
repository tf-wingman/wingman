import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Link,
  useLocation,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { ArrowDownToLine, ArrowLeft, RefreshCw } from "lucide-react";
import {
  ApiError,
  CopyValue,
  ErrorNotice,
  bytes,
  useConnection,
  useServiceQuery,
  type Page,
} from "@wingman/ui";

type StoredFile = {
  hash: string;
  display_name: string;
  alias_count: number;
  media_type: string;
  bytes: number;
  first_stored_at: string;
  availability: "available" | "unavailable";
};
type Preview = {
  kind: "text" | "raster" | "metadata";
  state: string;
  text?: string;
  truncated: boolean;
  data_base64?: string;
  media_type: string;
};

function Filters({
  initial,
  apply,
}: {
  initial: URLSearchParams;
  apply: (values: FormData) => void;
}) {
  return (
    <form
      className="filters"
      onSubmit={(event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        apply(new FormData(event.currentTarget));
      }}
    >
      <label className="search">
        Filename
        <input
          name="name"
          defaultValue={initial.get("name") || ""}
          placeholder="Find an original name"
        />
      </label>
      <label>
        Hash prefix
        <input
          name="hash_prefix"
          pattern="[0-9a-f]{0,64}"
          defaultValue={initial.get("hash_prefix") || ""}
        />
      </label>
      <label>
        Media type
        <input
          name="media_type"
          defaultValue={initial.get("media_type") || ""}
          placeholder="Any type"
        />
      </label>
      <label>
        Availability
        <select
          name="availability"
          defaultValue={initial.get("availability") || ""}
        >
          <option value="">All originals</option>
          <option value="available">Available</option>
          <option value="unavailable">Unavailable</option>
        </select>
      </label>
      <label>
        Stored from (UTC)
        <input
          name="stored_from"
          type="date"
          defaultValue={initial.get("stored_from")?.slice(0, 10) || ""}
        />
      </label>
      <label>
        Stored before (UTC)
        <input
          name="stored_until"
          type="date"
          defaultValue={initial.get("stored_until")?.slice(0, 10) || ""}
        />
      </label>
      <label>
        Sort
        <select
          name="sort"
          defaultValue={initial.get("sort") || "-first_stored_at"}
        >
          <option value="-first_stored_at">Newest first</option>
          <option value="first_stored_at">Oldest first</option>
          <option value="-bytes">Largest first</option>
          <option value="bytes">Smallest first</option>
        </select>
      </label>
      <button type="submit">Filter</button>
    </form>
  );
}

function FileInspector({ hash }: { hash: string }) {
  const cache = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const location = useLocation();
  const filename = search.get("filename");
  const { api } = useConnection();
  const detail = useServiceQuery<StoredFile>(
    `files/${hash}${filename ? `?filename=${encodeURIComponent(filename)}` : ""}`,
  );
  const excerpt = useServiceQuery<Preview>(`files/${hash}/preview`);
  const [cursor, setCursor] = useState<string | null>(null);
  const aliases = useServiceQuery<Page<{ filename: string }>>(
    `files/${hash}/names${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
  );
  const [downloadError, setDownloadError] = useState<Error | null>(null);
  const [preparing, setPreparing] = useState(false);
  const row = detail.data;
  const back = new URLSearchParams(search);
  back.delete("filename");

  async function retryAliases() {
    if (aliases.error instanceof ApiError && aliases.error.status === 410) {
      await cache.invalidateQueries({
        queryKey: [api.base, `files/${hash}/names`],
      });
      setCursor(null);
      return;
    }
    await aliases.refetch();
  }

  async function download() {
    if (!row) return;
    setPreparing(true);
    setDownloadError(null);
    const route = `files/${hash}/content?filename=${encodeURIComponent(filename || row.display_name)}`;
    try {
      const available = await fetch(api.url(route), { method: "HEAD" });
      if (!available.ok)
        throw new Error(
          "The original is unavailable. Retry the download when storage recovers.",
        );
      const link = document.createElement("a");
      link.href = api.url(route);
      link.download = filename || row.display_name;
      document.body.append(link);
      link.click();
      link.remove();
    } catch (cause) {
      setDownloadError(
        cause instanceof Error ? cause : new Error(String(cause)),
      );
    } finally {
      setPreparing(false);
    }
  }

  return (
    <aside className="inspector" aria-label="File details">
      <div className="inspector-heading">
        <Link to={`/files?${back}`} state={location.state}>
          <ArrowLeft size={14} aria-hidden="true" /> Back to files
        </Link>
        <span className="muted">Original</span>
      </div>
      <ErrorNotice error={detail.error} retry={() => detail.refetch()} />
      {!row ? (
        <div className="skeleton" aria-label="Loading file details" />
      ) : (
        <>
          <h2>{filename || row.display_name}</h2>
          <span className={`status ${row.availability}`}>
            {row.availability === "available" ? "Available" : "Unavailable"}
          </span>
          <dl>
            <div>
              <dt>SHA-256</dt>
              <dd>
                <CopyValue value={hash} />
              </dd>
            </div>
            <div>
              <dt>Size</dt>
              <dd className="mono">{bytes(row.bytes)}</dd>
            </div>
            <div>
              <dt>Media type</dt>
              <dd>{row.media_type}</dd>
            </div>
            <div>
              <dt>First stored (UTC)</dt>
              <dd>
                {new Date(row.first_stored_at)
                  .toISOString()
                  .replace("T", " ")
                  .replace("Z", " UTC")}
              </dd>
            </div>
          </dl>
          <button onClick={download} disabled={preparing}>
            <ArrowDownToLine size={15} aria-hidden="true" />
            {preparing ? "Preparing…" : "Download original"}
          </button>
          <ErrorNotice error={downloadError} retry={download} />
          <h3>Original names ({row.alias_count})</h3>
          <ErrorNotice error={aliases.error} retry={retryAliases} />
          {!row.alias_count ? (
            <p className="muted">No attachment names recorded.</p>
          ) : (
            <ul className="alias-list">
              {aliases.data?.items.map((alias) => (
                <li key={alias.filename}>
                  <button
                    className="text-button"
                    onClick={() => {
                      const next = new URLSearchParams(search);
                      next.set("filename", alias.filename);
                      setSearch(next, {
                        replace: true,
                        preventScrollReset: true,
                        state: location.state,
                      });
                    }}
                  >
                    {alias.filename}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {cursor && (
            <button onClick={() => setCursor(null)}>First names</button>
          )}
          {aliases.data?.next_cursor && (
            <button onClick={() => setCursor(aliases.data!.next_cursor)}>
              More names
            </button>
          )}
          <section className="preview">
            <h3>Preview</h3>
            <ErrorNotice
              error={excerpt.error}
              retry={() => excerpt.refetch()}
            />
            {!excerpt.data && excerpt.isLoading && <p>Loading preview…</p>}
            {excerpt.data?.kind === "text" && (
              <>
                <pre tabIndex={0}>{excerpt.data.text}</pre>
                {excerpt.data.truncated && (
                  <p>
                    Excerpt truncated. Download contains the complete original.
                  </p>
                )}
              </>
            )}
            {excerpt.data?.kind === "raster" && (
              <img
                alt={`Preview of ${filename || row.display_name}`}
                src={`data:image/png;base64,${excerpt.data.data_base64}`}
              />
            )}
            {excerpt.data?.kind === "metadata" && (
              <p>
                {(
                  {
                    unsupported: "Preview unavailable for this format.",
                    oversized: "The file exceeds the preview limit.",
                    invalid_content:
                      "The file could not be decoded for preview.",
                    invalid_encoding: "The text is not valid UTF-8.",
                  } as Record<string, string>
                )[excerpt.data.state] || excerpt.data.state}
              </p>
            )}
          </section>
        </>
      )}
    </aside>
  );
}

export function FilesPage() {
  const { hash } = useParams();
  const [search, setSearch] = useSearchParams();
  const location = useLocation();
  const cache = useQueryClient();
  const { api } = useConnection();
  const query = new URLSearchParams(search);
  query.delete("filename");
  const result = useServiceQuery<Page<StoredFile>>(`files?${query}`);
  const previous: (string | null)[] = location.state?.previousCursors || [];
  const filterKey = new URLSearchParams(query);
  filterKey.delete("cursor");
  const hasFilters = [
    "name",
    "hash_prefix",
    "media_type",
    "availability",
    "stored_from",
    "stored_until",
  ].some((key) => !!query.get(key));

  async function retry() {
    if (result.error instanceof ApiError && result.error.status === 410) {
      const next = new URLSearchParams(search);
      next.delete("cursor");
      const firstPage = new URLSearchParams(next);
      firstPage.delete("filename");
      await cache.invalidateQueries({
        queryKey: [api.base, `files?${firstPage}`],
      });
      setSearch(next, { state: { previousCursors: [] } });
      return;
    }
    await result.refetch();
  }

  function apply(values: FormData) {
    const next = new URLSearchParams();
    for (const [key, value] of values.entries()) {
      if (value)
        next.set(
          key,
          key.startsWith("stored_") ? `${value}T00:00:00Z` : String(value),
        );
    }
    setSearch(next, { state: { previousCursors: [] } });
  }

  return (
    <div className="page">
      <div className="page-heading">
        <h1>Files</h1>
        <button onClick={() => result.refetch()} disabled={result.isFetching}>
          <RefreshCw size={15} aria-hidden="true" />
          Refresh
        </button>
      </div>
      <div className={`file-workspace ${hash ? "has-detail" : ""}`}>
        <section className="catalog-panel" aria-label="File catalog">
          <Filters key={filterKey.toString()} initial={search} apply={apply} />
          <ErrorNotice
            error={result.error}
            retry={retry}
            observedAt={result.dataUpdatedAt}
          />
          {!result.data ? (
            result.isLoading && (
              <div className="skeleton" aria-label="Loading files" />
            )
          ) : !result.data.items.length ? (
            <div className="table-wrap empty">
              <p>
                {hasFilters
                  ? "No files match these filters."
                  : "No stored files."}
              </p>
              {hasFilters && <Link to="/files">Clear filters</Link>}
            </div>
          ) : (
            <>
              <div className="table-wrap">
                <table>
                  <caption className="sr-only">Stored immutable files</caption>
                  <thead>
                    <tr>
                      <th>Original name</th>
                      <th>Type</th>
                      <th className="numeric">Bytes</th>
                      <th>Stored (UTC)</th>
                      <th>Availability</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.data.items.map((row) => (
                      <tr
                        key={row.hash}
                        className={hash === row.hash ? "selected" : ""}
                      >
                        <td>
                          <Link
                            className="filename"
                            title={row.display_name}
                            to={`/files/${row.hash}?${search}`}
                            state={location.state}
                          >
                            {row.display_name.length > 42
                              ? row.display_name.slice(0, 39) + "…"
                              : row.display_name}
                          </Link>
                          <span className="subline mono" title={row.hash}>
                            {row.hash.slice(0, 12)} · {row.alias_count}{" "}
                            {row.alias_count === 1 ? "name" : "names"}
                          </span>
                        </td>
                        <td>{row.media_type}</td>
                        <td className="numeric mono">
                          {row.bytes.toLocaleString()}
                        </td>
                        <td>
                          <time dateTime={row.first_stored_at}>
                            {new Date(row.first_stored_at)
                              .toISOString()
                              .slice(0, 10)}
                          </time>
                        </td>
                        <td>
                          <span className={`status ${row.availability}`}>
                            {row.availability === "available"
                              ? "Available"
                              : "Unavailable"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="pagination">
                <span>{result.data.items.length} files on this page</span>
                <div className="buttons">
                  {!!previous.length && (
                    <button
                      onClick={() => {
                        const earlier = [...previous];
                        const cursor = earlier.pop();
                        const next = new URLSearchParams(search);
                        if (cursor) next.set("cursor", cursor);
                        else next.delete("cursor");
                        setSearch(next, {
                          state: { previousCursors: earlier },
                        });
                      }}
                    >
                      Previous page
                    </button>
                  )}
                  {result.data.next_cursor && (
                    <button
                      onClick={() => {
                        const next = new URLSearchParams(search);
                        next.set("cursor", result.data!.next_cursor!);
                        setSearch(next, {
                          state: {
                            previousCursors: [
                              ...previous,
                              search.get("cursor"),
                            ],
                          },
                        });
                      }}
                    >
                      Next page
                    </button>
                  )}
                </div>
              </div>
            </>
          )}
        </section>
        {hash && <FileInspector key={hash} hash={hash} />}
      </div>
    </div>
  );
}
