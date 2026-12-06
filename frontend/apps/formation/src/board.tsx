import { useState } from "react";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { ApiError, ErrorNotice, useConnection, type Page } from "@wingman/ui";
import type { Board, Lane, LaneCode, TaskCard } from "./models";
import { filtered, label, words } from "./models";
import { Observed } from "./common";
import { TaskFilters } from "./filters";

function BoardLane({
  lane,
  snapshot,
  fresh,
}: {
  lane: Lane;
  snapshot: string;
  fresh: boolean;
}) {
  const [search, setSearch] = useSearchParams();
  const location = useLocation();
  const { api } = useConnection();
  const cursorKey = `page_${lane.code}`;
  const cursor = search.get(cursorKey);
  const previous: (string | null)[] =
    location.state?.laneCursors?.[lane.code] || [];
  const query = filtered(search);
  query.set("snapshot", snapshot);
  query.set("lane", lane.code);
  query.set("limit", "25");
  if (cursor) query.set("cursor", cursor);
  const page = useQuery({
    queryKey: [api.base, `tasks?${query}`],
    enabled: !!cursor,
    queryFn: ({ signal }) => api.get<Page<TaskCard>>(`tasks?${query}`, signal),
    placeholderData: keepPreviousData,
  });
  const loaded = cursor ? page.data : lane;
  const busy = !fresh || (cursor && page.isFetching);
  function move(next: string | null, history: (string | null)[]) {
    const params = new URLSearchParams(search);
    params.set("snapshot", snapshot);
    if (next) params.set(cursorKey, next);
    else params.delete(cursorKey);
    setSearch(params, {
      state: {
        ...location.state,
        laneCursors: {
          ...location.state?.laneCursors,
          [lane.code]: history.slice(-64),
        },
      },
    });
  }
  return (
    <section className="board-lane" aria-label={`${lane.label} lane`}>
      <div className="lane-heading">
        <h2>{lane.label}</h2>
        <span className="mono" aria-label={`${lane.total} tasks`}>
          {lane.total.toLocaleString()}
        </span>
      </div>
      <ErrorNotice
        error={cursor ? page.error : null}
        retry={() => page.refetch()}
      />
      <div className="lane-cards" aria-busy={!!busy}>
        {loaded?.items.map((task) => {
          const target = new URLSearchParams(search);
          target.set("selected", task.id);
          return (
            <Link
              key={task.id}
              data-task-id={task.id}
              className={`task-card ${search.get("selected") === task.id ? "selected" : ""}`}
              to={`/tasks/${task.id}?${target}`}
            >
              <span className="task-card-project">{label(task.project)}</span>
              <h3>{task.title}</h3>
              <span className={`status task-status status-${task.status}`}>
                {words(task.status)}
              </span>
              {task.active_role && (
                <span className="task-card-worker">
                  {words(task.active_role)} · {label(task.active_agent)}
                </span>
              )}
              {task.prior_phase && (
                <span className="muted">
                  Saved phase · {words(task.prior_phase)}
                </span>
              )}
              <span className="task-card-date">
                <Observed at={task.last_change_at} />
                <span className="mono" title={task.id}>
                  {task.id.slice(-8)}
                </span>
              </span>
            </Link>
          );
        })}
        {loaded && !loaded.items.length && (
          <p className="lane-empty">No tasks</p>
        )}
        {!loaded && (
          <div className="skeleton" aria-label={`Loading ${lane.label}`} />
        )}
      </div>
      <div className="lane-paging">
        {cursor && (
          <button
            disabled={!!busy}
            onClick={() => {
              const history = [...previous];
              move(history.pop() || null, history);
            }}
          >
            {previous.length ? "Previous" : "First page"}
          </button>
        )}
        {loaded?.next_cursor && (
          <button
            disabled={!!busy}
            onClick={() => move(loaded.next_cursor, [...previous, cursor])}
          >
            Next page
          </button>
        )}
        <span className="muted">{loaded?.items.length ?? 0} loaded</span>
      </div>
    </section>
  );
}

export function BoardPage() {
  const [search, setSearch] = useSearchParams();
  const { api } = useConnection();
  const cache = useQueryClient();
  const [refresh, setRefresh] = useState(0);
  const query = filtered(search);
  query.set("limit", "25");
  if (search.get("snapshot")) query.set("snapshot", search.get("snapshot")!);
  const result = useQuery({
    queryKey: [api.base, `board?${query}`, refresh],
    queryFn: ({ signal }) => api.get<Board>(`board?${query}`, signal),
    placeholderData: keepPreviousData,
  });
  const board = result.data;
  function freshSnapshot() {
    const next = filtered(search);
    const request = new URLSearchParams(next);
    request.set("limit", "25");
    // Keep the last timestamped snapshot if this fresh read fails. updatedAt=0
    // makes the seeded query stale, so it still performs the requested read.
    if (board)
      cache.setQueryData([api.base, `board?${request}`, refresh + 1], board, {
        updatedAt: 0,
      });
    if (search.has("selected")) next.set("selected", search.get("selected")!);
    if (search.has("lane")) next.set("lane", search.get("lane")!);
    setSearch(next, { replace: true });
    setRefresh((value) => value + 1);
  }
  const lane: LaneCode =
    board?.lanes.find((row) => row.code === search.get("lane"))?.code ||
    "queue";
  return (
    <div className="page formation-board-page">
      <div className="page-heading">
        <h1>Board</h1>
        <button onClick={freshSnapshot} disabled={result.isFetching}>
          Refresh
        </button>
      </div>
      <ErrorNotice
        error={result.error}
        retry={() =>
          result.error instanceof ApiError && result.error.status === 410
            ? freshSnapshot()
            : result.refetch()
        }
        observedAt={result.dataUpdatedAt}
      />
      {!board ? (
        result.isLoading && (
          <div className="skeleton" aria-label="Loading board" />
        )
      ) : (
        <>
          <TaskFilters choices={board.filter_choices} />
          <div className="board-observation">
            <span>
              {board.lanes
                .reduce((sum, lane) => sum + lane.total, 0)
                .toLocaleString()}{" "}
              tasks · <Observed at={board.as_of} />
              {result.isFetching && " · Refreshing"}
            </span>
            {search.get("selected") && (
              <Link to={`/tasks/${search.get("selected")}?${search}`}>
                Selected task {search.get("selected")!.slice(-8)}
              </Link>
            )}
          </div>
          <label className="mobile-lane-picker">
            Lane
            <select
              aria-label="Lane"
              value={
                board.lanes.some((row) => row.code === lane) ? lane : "queue"
              }
              onChange={(event) => {
                const next = new URLSearchParams(search);
                next.set("lane", event.target.value);
                setSearch(next, { replace: true });
              }}
            >
              {board.lanes.map((row) => (
                <option key={row.code} value={row.code}>
                  {row.label} · {row.total.toLocaleString()}
                </option>
              ))}
            </select>
          </label>
          <div
            className="task-board"
            data-visible-lane={lane}
            aria-label="Task board"
            aria-busy={result.isFetching}
          >
            {board.lanes.map((row) => (
              <div
                className={`lane-container ${row.code === lane ? "visible-lane" : ""}`}
                key={`${board.snapshot}:${row.code}`}
              >
                <BoardLane
                  lane={row}
                  snapshot={board.snapshot}
                  fresh={!result.isPlaceholderData && !result.isFetching}
                />
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
