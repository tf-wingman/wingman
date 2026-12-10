import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import {
  useInfiniteQuery,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Link,
  createBrowserRouter,
  RouterProvider,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import {
  Ellipsis,
  Inbox,
  Menu as MenuIcon,
  PanelLeft,
  Search,
  SquarePen,
} from "lucide-react";
import {
  ApiError,
  ConnectionForm,
  Dialog,
  ErrorNotice,
  ServiceProvider,
  ThemePicker,
  useConnection,
  type Page,
} from "@wingman/ui";
import "@wingman/ui/style.css";
import { useDraftIds } from "./draft-ids";
import { Menu } from "./menu";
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
          <Fleet
            key={`${endpoint}/${meta.deployment.id}`}
            deployment={meta.deployment.id}
          />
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

function instancePath(id: string) {
  return `instances/${encodeURIComponent(id)}`;
}

function openInstance(instance: Instance) {
  return !instance.ended_at && instance.status !== "ended";
}

function workspaceName(instance: Instance) {
  return instance.workspace.split("/").filter(Boolean).at(-1) ?? "/";
}

function ThreadIcon({ instance }: { instance: Instance }) {
  return (
    <span className="coding-thread-icon" aria-hidden="true">
      {workspaceName(instance).slice(0, 1).toUpperCase()}
    </span>
  );
}

const desktopMedia = window.matchMedia("(min-width: 701px)");

function subscribeWidth(change: () => void) {
  desktopMedia.addEventListener("change", change);
  return () => desktopMedia.removeEventListener("change", change);
}

function focusInbox() {
  document
    .querySelector<HTMLButtonElement>(
      "#coding-inbox .coding-fleet-heading button",
    )
    ?.focus({ preventScroll: true });
}

function Fleet({ deployment }: { deployment: string }) {
  const { instanceId } = useParams();
  const { api, endpoint, meta } = useConnection();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [dialog, showDialog] = useState<"new" | "preferences" | null>(null);
  const [railOpen, setRailOpen] = useState(
    () => sessionStorage.getItem("wingman-coding-rail") !== "closed",
  );
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [finding, setFinding] = useState(false);
  const [filter, setFilter] = useState("");
  const inboxScroll = useRef<HTMLDivElement>(null);
  const drawerTrigger = useRef<HTMLButtonElement>(null);
  const findInput = useRef<HTMLInputElement>(null);
  const desktop = useSyncExternalStore(
    subscribeWidth,
    () => desktopMedia.matches,
  );
  const lifecycle = search.get("fleet") === "ended" ? "ended" : "open";
  const inboxKey = [api.base, "coding-inbox", lifecycle] as const;
  const lastOpenKey = `wingman-coding-last:${deployment}`;
  const lastOpen =
    !instanceId && lifecycle === "open"
      ? localStorage.getItem(lastOpenKey)
      : null;
  const fleet = useInfiniteQuery({
    queryKey: inboxKey,
    initialPageParam: null as string | null,
    queryFn: ({ signal, pageParam }) => {
      const query = new URLSearchParams({ lifecycle, limit: "50" });
      if (pageParam) query.set("cursor", pageParam);
      return api.get<Page<Instance>>(`instances?${query}`, signal);
    },
    getNextPageParam: (page) => page.next_cursor,
  });
  const directory = fleet.data?.pages.flatMap((page) => page.items) ?? [];
  const indexed = new Map(directory.map((instance) => [instance.id, instance]));
  const previous = useQuery({
    queryKey: [api.base, lastOpen ? instancePath(lastOpen) : ""],
    queryFn: ({ signal }) => api.get<Instance>(instancePath(lastOpen!), signal),
    enabled: !!lastOpen && !indexed.has(lastOpen),
  });
  const previousRecord = lastOpen
    ? (indexed.get(lastOpen) ?? previous.data)
    : undefined;
  const restoring = !!lastOpen && !previousRecord && previous.isPending;
  const nextInstance =
    previousRecord && openInstance(previousRecord)
      ? previousRecord.id
      : directory[0]?.id;
  useEffect(() => {
    if (!instanceId && lifecycle === "open" && !restoring && nextInstance)
      void navigate(
        { pathname: `/${nextInstance}`, search: search.toString() },
        { replace: true },
      );
  }, [instanceId, lifecycle, restoring, nextInstance, navigate, search]);

  const draftIds = useDraftIds(api.base);
  const draftLookups = useQueries({
    queries: (lifecycle === "open" ? draftIds : [])
      .filter((id) => !indexed.has(id))
      .map((id) => ({
        queryKey: [api.base, instancePath(id)],
        queryFn: ({ signal }) => api.get<Instance>(instancePath(id), signal),
      })),
  });
  const draftRows =
    lifecycle === "open"
      ? [
          ...directory,
          ...draftLookups.flatMap(({ data }) => (data ? [data] : [])),
        ].filter(
          (instance) =>
            draftIds.includes(instance.id) && openInstance(instance),
        )
      : [];
  const draftSet = new Set(draftRows.map(({ id }) => id));
  const matches = filter.trim().toLocaleLowerCase();
  const match = (row: Instance) =>
    !matches ||
    `${row.label} ${row.workspace} ${row.node.label ?? row.node.id}`
      .toLocaleLowerCase()
      .includes(matches);
  const visibleDrafts = draftRows.filter(match);
  const visibleThreads = directory.filter(
    (row) => !draftSet.has(row.id) && match(row),
  );
  const inboxHidden = !!instanceId && (desktop ? !railOpen : !drawerOpen);

  function toggleInbox() {
    if (desktop) {
      sessionStorage.setItem(
        "wingman-coding-rail",
        railOpen ? "closed" : "open",
      );
      setRailOpen(!railOpen);
      requestAnimationFrame(() => {
        if (railOpen) drawerTrigger.current?.focus();
        else focusInbox();
      });
    } else if (drawerOpen) closeDrawer();
    else {
      setDrawerOpen(true);
      requestAnimationFrame(focusInbox);
    }
  }

  function closeDrawer() {
    setDrawerOpen(false);
    if (!desktop) requestAnimationFrame(() => drawerTrigger.current?.focus());
  }

  function changeView(value: "open" | "ended") {
    const next = new URLSearchParams(search);
    if (value === "ended") next.set("fleet", "ended");
    else next.delete("fleet");
    next.delete("fleetPage");
    setSearch(next);
    setFilter("");
  }

  function refreshInbox() {
    void cache.resetQueries({ queryKey: inboxKey, exact: true });
  }

  const instanceSearch = new URLSearchParams(search);
  instanceSearch.delete("entries");
  const renderRows = (rows: Instance[]) => (
    <ul className="coding-instances">
      {rows.map((instance) => (
        <li key={instance.id}>
          <Link
            to={{
              pathname: `/${instance.id}`,
              search: instanceSearch.toString(),
            }}
            aria-current={instance.id === instanceId ? "page" : undefined}
            onClick={() => {
              if (!desktop) setDrawerOpen(false);
              if (instance.id === instanceId)
                requestAnimationFrame(() =>
                  document
                    .querySelector<HTMLTextAreaElement>(
                      ".coding-session-composer textarea",
                    )
                    ?.focus({ preventScroll: true }),
                );
            }}
          >
            <ThreadIcon instance={instance} />
            <span className="coding-row-content">
              <span className="coding-instance-name" title={instance.label}>
                {instance.label}
              </span>
              <span
                className="coding-instance-meta"
                title={`${instance.workspace} · ${instance.node.label ?? instance.node.id}`}
              >
                <span className="mono">{workspaceName(instance)}</span>
                <span className="coding-row-host">
                  ·{" "}
                  {(instance.node.label || instance.node.id).split("@").at(-1)}
                </span>
              </span>
            </span>
            {instance.reachability === "offline" ||
            instance.waiting_for_decision ? (
              <span
                className="coding-indicator"
                data-unreachable={instance.reachability === "offline"}
                aria-label={
                  instance.reachability === "offline"
                    ? "Offline"
                    : "Decision needed"
                }
                title={
                  instance.reachability === "offline"
                    ? "Offline"
                    : "Decision needed"
                }
                role="img"
              />
            ) : null}
          </Link>
        </li>
      ))}
    </ul>
  );

  return (
    <div
      className="coding-workspace"
      data-instance-selected={!!instanceId}
      data-rail={railOpen ? "open" : "closed"}
      data-drawer={drawerOpen ? "open" : "closed"}
    >
      {dialog === "new" && (
        <NewThread
          close={() => showDialog(null)}
          opened={(id) => {
            showDialog(null);
            setDrawerOpen(false);
            void cache.invalidateQueries({
              queryKey: [api.base, "coding-inbox", "open"],
              exact: true,
            });
            void navigate(`/${id}`);
          }}
        />
      )}
      {dialog === "preferences" && (
        <Dialog title="Preferences" close={() => showDialog(null)}>
          <div className="coding-preferences">
            <span>{meta?.deployment.label}</span>
            <ThemePicker />
            <ConnectionForm key={endpoint} />
          </div>
        </Dialog>
      )}
      {drawerOpen && (
        <button
          className="coding-drawer-scrim"
          type="button"
          aria-label="Close Inbox"
          onClick={closeDrawer}
        />
      )}
      <aside
        className="coding-fleet"
        id="coding-inbox"
        aria-label="Fleet"
        inert={inboxHidden}
        aria-hidden={inboxHidden || undefined}
        onKeyDown={(event) => {
          if (
            event.key === "Escape" &&
            drawerOpen &&
            !event.defaultPrevented &&
            !(event.target as HTMLElement).closest("[popover]:popover-open")
          )
            closeDrawer();
        }}
      >
        <div className="coding-fleet-heading">
          <h1 className="coding-visually-hidden">Wingman Coding Inbox</h1>
          <Menu
            label="Inbox menu"
            icon={<MenuIcon size={16} aria-hidden="true" />}
            items={[
              { label: "Preferences", run: () => showDialog("preferences") },
              {
                label: lifecycle === "ended" ? "Open threads" : "Ended threads",
                run: () => changeView(lifecycle === "ended" ? "open" : "ended"),
              },
              { label: "Refresh threads", run: refreshInbox },
            ]}
          />
          {instanceId && (
            <button
              className="coding-icon-button"
              type="button"
              onClick={toggleInbox}
              aria-label="Collapse Inbox"
              title="Collapse Inbox"
              aria-controls="coding-inbox"
            >
              <PanelLeft size={16} aria-hidden="true" />
            </button>
          )}
        </div>
        <div className="coding-inbox-content" ref={inboxScroll} tabIndex={-1}>
          <nav className="coding-inbox-actions" aria-label="Inbox actions">
            <button
              type="button"
              onClick={() => {
                changeView("open");
                setFinding(false);
              }}
            >
              <Inbox size={16} aria-hidden="true" /> Threads
            </button>
            <button
              type="button"
              onClick={() => {
                setFinding(true);
                requestAnimationFrame(() => findInput.current?.focus());
              }}
            >
              <Search size={16} aria-hidden="true" /> Find thread
            </button>
            <button type="button" onClick={() => showDialog("new")}>
              <SquarePen size={16} aria-hidden="true" /> New thread
            </button>
          </nav>
          {finding && (
            <label className="coding-find">
              <span className="coding-visually-hidden">
                Find by title, workspace or node
              </span>
              <input
                type="search"
                ref={findInput}
                placeholder="Find threads…"
                value={filter}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    event.stopPropagation();
                    setFilter("");
                    setFinding(false);
                    inboxScroll.current
                      ?.querySelector<HTMLButtonElement>(
                        ".coding-inbox-actions button:nth-child(2)",
                      )
                      ?.focus();
                  }
                }}
                onChange={(event) => setFilter(event.target.value)}
              />
            </label>
          )}
          <ErrorNotice
            error={fleet.error}
            observedAt={fleet.dataUpdatedAt}
            retry={() => {
              if (fleet.error instanceof ApiError && fleet.error.status === 410)
                refreshInbox();
              else if (fleet.isFetchNextPageError) void fleet.fetchNextPage();
              else void fleet.refetch();
            }}
          />
          {visibleDrafts.length > 0 && (
            <section className="coding-inbox-group" aria-label="Drafts">
              <h2>Drafts</h2>
              {renderRows(visibleDrafts)}
            </section>
          )}
          <section
            className="coding-inbox-group"
            aria-label={
              lifecycle === "ended" ? "Ended threads" : "Open threads"
            }
          >
            <h2>{lifecycle === "ended" ? "Ended threads" : "Open threads"}</h2>
            {fleet.isPending && (
              <p role="status" className="coding-note">
                Loading threads…
              </p>
            )}
            {renderRows(visibleThreads)}
            {fleet.data && !visibleDrafts.length && !visibleThreads.length && (
              <p className="coding-note">
                {matches
                  ? fleet.hasNextPage
                    ? "No matches on loaded pages"
                    : "No matching threads"
                  : `No ${lifecycle} threads`}
              </p>
            )}
            {fleet.hasNextPage && (
              <button
                className="coding-more-threads"
                type="button"
                disabled={fleet.isFetching}
                onClick={() => fleet.fetchNextPage()}
              >
                {fleet.isFetchingNextPage
                  ? "Loading…"
                  : matches
                    ? "Search next page"
                    : "More threads"}
              </button>
            )}
          </section>
        </div>
      </aside>
      <section
        className={instanceId ? "coding-detail" : "coding-detail coding-empty"}
        aria-label={instanceId ? "Selected instance" : "Conversation"}
        inert={!desktop && drawerOpen}
      >
        {instanceId ? (
          <InstanceDetail
            key={instanceId}
            id={instanceId}
            rememberKey={lastOpenKey}
            inboxExpanded={desktop ? railOpen : drawerOpen}
            toggleInbox={toggleInbox}
            drawerTrigger={drawerTrigger}
            preferences={() => showDialog("preferences")}
          />
        ) : (
          <p className="coding-note">
            {restoring || fleet.isPending
              ? "Opening a thread…"
              : "Select a thread"}
          </p>
        )}
      </section>
    </div>
  );
}

function InstanceDetail({
  id,
  rememberKey,
  inboxExpanded,
  toggleInbox,
  drawerTrigger,
  preferences,
}: {
  id: string;
  rememberKey: string;
  inboxExpanded: boolean;
  toggleInbox: () => void;
  drawerTrigger: React.RefObject<HTMLButtonElement | null>;
  preferences: () => void;
}) {
  const { api, meta } = useConnection();
  const [details, showDetails] = useState(false);
  const path = instancePath(id);
  const query = useQuery({
    queryKey: [api.base, path],
    queryFn: ({ signal }) => api.get<Instance>(path, signal),
    refetchInterval: ({ state }) =>
      state.data?.status === "provisioning" ? 1200 : false,
  });
  const instance = query.data;
  useEffect(() => {
    if (instance && openInstance(instance))
      localStorage.setItem(rememberKey, instance.id);
  }, [instance, rememberKey]);
  return (
    <>
      <header className="coding-thread-heading">
        <button
          className="coding-icon-button coding-reopen-inbox"
          type="button"
          ref={drawerTrigger}
          onClick={toggleInbox}
          aria-label="Threads"
          title="Threads"
          aria-controls="coding-inbox"
          aria-expanded={inboxExpanded}
        >
          <PanelLeft size={16} aria-hidden="true" />
        </button>
        {instance && (
          <>
            <div className="coding-thread-title">
              <ThreadIcon instance={instance} />
              <span className="coding-location" title={instance.workspace}>
                {workspaceName(instance)}
              </span>
              <span className="coding-crumb-separator" aria-hidden="true">
                /
              </span>
              <h2 title={instance.label}>{instance.label}</h2>
            </div>
            <Menu
              label="Thread menu"
              icon={<Ellipsis size={16} aria-hidden="true" />}
              items={[
                { label: "Thread details", run: () => showDetails(true) },
                { label: "Preferences", run: preferences },
              ]}
            />
          </>
        )}
      </header>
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
      {instance && <Thread instance={instance} />}
      {instance && details && (
        <Dialog title="Thread details" close={() => showDetails(false)}>
          <div className="coding-thread-details">
            <p className="mono">{instance.workspace}</p>
            <p>
              {instance.node.label || instance.node.id} ·{" "}
              {words(instance.reachability)}
            </p>
            <p className="mono">{instance.id}</p>
            <p>
              {instance.group.label || words(instance.base_group)} ·{" "}
              {provider(instance.connector)} · {instance.model} ·{" "}
              {words(instance.effort || "default")}
            </p>
            {instance.project_id &&
              (meta?.public_web_bases.formation ? (
                <a
                  href={`${meta.public_web_bases.formation.replace(/\/$/, "")}/projects/${instance.project_id}`}
                >
                  Project {instance.project_id}
                </a>
              ) : (
                <p>Project {instance.project_id}</p>
              ))}
            <button type="button" onClick={() => showDetails(false)}>
              Close
            </button>
          </div>
        </Dialog>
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
