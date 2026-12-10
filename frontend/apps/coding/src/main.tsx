import { useState } from "react";
import { createRoot } from "react-dom/client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Link,
  createBrowserRouter,
  RouterProvider,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import {
  ApiError,
  ConnectionForm,
  ErrorNotice,
  ServiceProvider,
  ThemePicker,
  useConnection,
  useServiceQuery,
  type Page,
} from "@wingman/ui";
import "@wingman/ui/style.css";
import { type Instance, provider, words } from "./models";
import { NewThread } from "./new-thread";
import { Thread } from "./thread";
import "./coding.css";

function CodingApp() {
  const { endpoint, meta } = useConnection();
  return (
    <div className="coding-app">
      <a className="skip-link" href="#coding-main">
        Skip to content
      </a>
      <main id="coding-main" tabIndex={-1}>
        {meta ? (
          <Fleet key={endpoint} />
        ) : (
          <div className="page connection-page">
            <h1>Wingman Coding</h1>
            <ConnectionForm key={endpoint} />
            <ThemePicker />
          </div>
        )}
      </main>
    </div>
  );
}

function Preferences() {
  const { endpoint, meta } = useConnection();
  return (
    <details className="coding-preferences">
      <summary>Preferences</summary>
      <div>
        <span>{meta?.deployment.label}</span>
        <ThemePicker />
        <ConnectionForm key={endpoint} />
      </div>
    </details>
  );
}

function Fleet() {
  const { instanceId } = useParams();
  const { api } = useConnection();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [railOpen, setRailOpen] = useState(
    () => sessionStorage.getItem("wingman-coding-rail") !== "closed",
  );
  function toggleRail() {
    sessionStorage.setItem("wingman-coding-rail", railOpen ? "closed" : "open");
    setRailOpen(!railOpen);
  }
  const lifecycle = search.get("fleet") === "ended" ? "ended" : "open";
  const cursor = search.get("fleetPage");
  const query = new URLSearchParams({ lifecycle, limit: "50" });
  if (cursor) query.set("cursor", cursor);
  const fleet = useServiceQuery<Page<Instance>>(`instances?${query}`);

  function updatePage(value: string | null) {
    const next = new URLSearchParams(search);
    if (value) next.set("fleetPage", value);
    else next.delete("fleetPage");
    setSearch(next);
  }

  const instanceSearch = new URLSearchParams(search);
  instanceSearch.delete("entries");
  return (
    <div
      className="coding-workspace"
      data-instance-selected={!!instanceId}
      data-rail={railOpen ? "open" : "closed"}
    >
      {creating && (
        <NewThread
          close={() => setCreating(false)}
          opened={(id) => {
            setCreating(false);
            void cache.invalidateQueries({
              queryKey: [api.base, "instances?lifecycle=open&limit=50"],
              exact: true,
            });
            void navigate(`/${id}`);
          }}
        />
      )}
      <aside className="coding-fleet" aria-label="Fleet">
        <div className="coding-fleet-heading">
          <h1>
            Wingman <span>Coding</span>
          </h1>
          <button
            type="button"
            disabled={fleet.isFetching}
            onClick={() => (cursor ? updatePage(null) : void fleet.refetch())}
          >
            Refresh
          </button>
        </div>
        <button
          className="coding-new-button"
          type="button"
          onClick={() => setCreating(true)}
        >
          <span aria-hidden="true">＋</span> New thread
        </button>
        <nav className="coding-views" aria-label="Instance lifecycle">
          <Link to="/" aria-current={lifecycle === "open" ? "page" : undefined}>
            Open
          </Link>
          <Link
            to="/?fleet=ended"
            aria-current={lifecycle === "ended" ? "page" : undefined}
          >
            Ended
          </Link>
        </nav>
        <ErrorNotice
          error={fleet.error}
          observedAt={fleet.dataUpdatedAt}
          retry={() => {
            if (
              cursor &&
              fleet.error instanceof ApiError &&
              fleet.error.status === 410
            ) {
              updatePage(null);
            } else void fleet.refetch();
          }}
        />
        {fleet.isPending && (
          <p role="status" className="coding-note">
            Loading instances…
          </p>
        )}
        {fleet.data?.items.length === 0 && (
          <p className="coding-note">No {lifecycle} instances.</p>
        )}
        <ul className="coding-instances">
          {fleet.data?.items.map((instance) => (
            <li key={instance.id}>
              <Link
                to={{
                  pathname: `/${instance.id}`,
                  search: instanceSearch.toString(),
                }}
                aria-current={instance.id === instanceId ? "page" : undefined}
              >
                <span className="coding-instance-name">
                  {instance.label}
                  {(instance.waiting_for_decision ||
                    instance.status !== "idle") && (
                    <span
                      className="coding-state"
                      data-status={instance.status}
                    >
                      {instance.waiting_for_decision &&
                      instance.reachability !== "offline"
                        ? "Decision needed"
                        : words(instance.status)}
                    </span>
                  )}
                </span>
                <span className="coding-instance-meta">
                  {instance.node.label || instance.node.id} ·{" "}
                  {provider(instance.connector)}
                  {instance.reachability === "offline" && " · Offline"}
                </span>
              </Link>
            </li>
          ))}
        </ul>
        {(cursor || fleet.data?.next_cursor) && (
          <div className="coding-page-controls">
            {cursor && (
              <button onClick={() => updatePage(null)}>First page</button>
            )}
            {fleet.data?.next_cursor && (
              <button onClick={() => updatePage(fleet.data!.next_cursor)}>
                Next page
              </button>
            )}
          </div>
        )}
        {!instanceId && <Preferences />}
      </aside>
      {instanceId ? (
        <section className="coding-detail" aria-label="Selected instance">
          <InstanceDetail
            key={instanceId}
            id={instanceId}
            railOpen={railOpen}
            toggleRail={toggleRail}
            fleetSearch={instanceSearch.toString()}
          />
        </section>
      ) : (
        <section
          className="coding-detail coding-empty"
          aria-label="Conversation"
        >
          <div>
            <h2>Wingman Coding</h2>
            <p>Open a thread to continue, or start in a new workspace.</p>
          </div>
        </section>
      )}
    </div>
  );
}

function InstanceDetail({
  id,
  railOpen,
  toggleRail,
  fleetSearch,
}: {
  id: string;
  railOpen: boolean;
  toggleRail: () => void;
  fleetSearch: string;
}) {
  const { api, meta } = useConnection();
  const path = `instances/${encodeURIComponent(id)}`;
  const query = useQuery({
    queryKey: [api.base, path],
    queryFn: ({ signal }) => api.get<Instance>(path, signal),
    refetchInterval: ({ state }) =>
      state.data?.status === "provisioning" ? 1200 : false,
  });
  const instance = query.data;
  return (
    <>
      {query.isPending && (
        <p className="coding-note" role="status">
          Loading instance…
        </p>
      )}
      <ErrorNotice
        error={query.error}
        observedAt={query.dataUpdatedAt}
        retry={() => query.refetch()}
      />
      {instance && (
        <>
          <header className="coding-thread-heading">
            <Link
              className="coding-back"
              to={{ pathname: "/", search: fleetSearch }}
            >
              Threads
            </Link>
            <button
              className="coding-rail-toggle"
              type="button"
              onClick={toggleRail}
              aria-expanded={railOpen}
            >
              Threads
            </button>
            <div className="coding-thread-title">
              <h2 title={instance.label}>{instance.label}</h2>
              <span className="coding-location" title={instance.workspace}>
                {instance.node.label || instance.node.id} ·{" "}
                {instance.workspace.split("/").filter(Boolean).at(-1) ?? "/"}
              </span>
            </div>
            <details className="coding-thread-context">
              <summary>Details</summary>
              <div className="coding-context-popup">
                <p>{instance.workspace}</p>
                <p>{instance.id}</p>
                <p>
                  {instance.group.label || words(instance.base_group)} ·{" "}
                  {provider(instance.connector)} · {instance.model} ·{" "}
                  {words(instance.effort || "default")} ·{" "}
                  {words(instance.reachability)}
                </p>
                {instance.project_id && (
                  <p>
                    {meta?.public_web_bases.formation ? (
                      <a
                        href={`${meta.public_web_bases.formation.replace(/\/$/, "")}/projects/${instance.project_id}`}
                      >
                        Project {instance.project_id}
                      </a>
                    ) : (
                      <span>Project {instance.project_id}</span>
                    )}
                  </p>
                )}
              </div>
            </details>
            <Preferences />
          </header>
          <Thread instance={instance} />
        </>
      )}
    </>
  );
}

const router = createBrowserRouter(
  [
    { path: "/:instanceId?", element: <CodingApp /> },
    { path: "*", element: <Link to="/">Open Coding workspace</Link> },
  ],
  { basename: import.meta.env.BASE_URL },
);

createRoot(document.getElementById("root")!).render(
  <ServiceProvider service="hangar" preferences="coding">
    <RouterProvider router={router} />
  </ServiceProvider>,
);
