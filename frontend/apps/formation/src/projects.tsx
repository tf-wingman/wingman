import { CopyValue, ErrorNotice, useServiceQuery } from "@wingman/ui";
import { Link, useParams } from "react-router-dom";
import { type Project, label } from "./models";
import { useDirectory } from "./common";

export function ProjectsPage() {
  const { id } = useParams();
  const { result, search, setSearch, controls, retry } = useDirectory<Project>(
    "projects",
    ["q"],
  );
  const detail = useServiceQuery<Project>(`projects/${id}`, !!id);
  const project = detail.data;
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Projects</h1>
        <button onClick={() => result.refetch()} disabled={result.isFetching}>
          Refresh
        </button>
      </div>
      <form
        className="filters"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const next = new URLSearchParams();
          const q = String(data.get("q") || "").trim();
          if (q) next.set("q", q);
          setSearch(next, { state: {} });
        }}
      >
        <label>
          Search projects
          <input
            name="q"
            type="search"
            defaultValue={search.get("q") || ""}
            key={search.get("q")}
          />
        </label>
        <button type="submit">Search</button>
        {search.get("q") && <Link to="/projects">Clear filters</Link>}
      </form>
      <div className={`record-workspace ${id ? "has-detail" : ""}`}>
        <section className="catalog-panel" aria-label="Projects">
          <ErrorNotice
            error={result.error}
            retry={retry}
            observedAt={result.dataUpdatedAt}
          />
          {!result.data && result.isLoading && (
            <div className="skeleton" aria-label="Loading projects" />
          )}
          {result.data &&
            (!result.data.items.length ? (
              <div className="empty">
                {search.get("q") ? "No matching projects." : "No projects."}
              </div>
            ) : (
              <div className="table-wrap">
                <table>
                  <caption className="sr-only">
                    Projects, Project Managers, workspaces and Task counts
                  </caption>
                  <thead>
                    <tr>
                      <th>Project</th>
                      <th>Project Manager</th>
                      <th>Workspace</th>
                      <th>Tasks</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.data.items.map((row) => (
                      <tr
                        key={row.id}
                        className={row.id === id ? "selected" : ""}
                      >
                        <td>
                          <Link to={`/projects/${row.id}?${search}`}>
                            {row.name}
                          </Link>
                        </td>
                        <td>{label(row.project_manager)}</td>
                        <td className="mono">{row.workspace}</td>
                        <td className="mono">
                          {row.task_count.toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          {controls}
        </section>
        {id && (
          <aside className="inspector" aria-label="Project details">
            <div className="inspector-heading">
              <h2>{project?.name || "Project"}</h2>
              <Link to={`/projects?${search}`}>Back</Link>
            </div>
            <ErrorNotice error={detail.error} retry={() => detail.refetch()} />
            {project && (
              <>
                <CopyValue value={project.id} />
                <dl>
                  <div>
                    <dt>Project Manager</dt>
                    <dd>{label(project.project_manager)}</dd>
                  </div>
                  <div>
                    <dt>Workspace</dt>
                    <dd className="mono">{project.workspace}</dd>
                  </div>
                  <div>
                    <dt>Tasks</dt>
                    <dd>{project.task_count.toLocaleString()}</dd>
                  </div>
                  <div>
                    <dt>Project Library</dt>
                    <dd className="mono">{project.library_id}</dd>
                  </div>
                </dl>
                <Link
                  to={`/board?project_id=${encodeURIComponent(project.id)}`}
                >
                  Open project board
                </Link>
                {!!project.resources.length && (
                  <>
                    <h3>Resources</h3>
                    <dl>
                      {project.resources.map((resource, index) => (
                        <div key={index}>
                          <dt>
                            {resource.label} · {resource.kind}
                          </dt>
                          <dd className="mono">{resource.reference}</dd>
                        </div>
                      ))}
                    </dl>
                  </>
                )}
              </>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}
