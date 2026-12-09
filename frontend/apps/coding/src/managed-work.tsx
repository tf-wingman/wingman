import { ErrorNotice } from "@wingman/ui";
import { useConfiguredService } from "./coding-api";
import { FormationLink } from "./formation";
import type { Instance } from "./models";
import { ProjectRequests } from "./project-requests";
import { TaskWork } from "./task-work";

export function ManagedWork({
  instance,
  taskId,
  files,
}: {
  instance: Instance;
  taskId: string | null;
  files: ReturnType<typeof useConfiguredService>;
}) {
  const project =
    instance.base_group === "project_manager" ? instance.project_id : null;
  const id = project ?? (instance.base_group === "drone" ? taskId : null);
  const formation = useConfiguredService("formation", !!id);
  if (!id) return null;
  if (!formation.api)
    return (
      <section
        className="coding-managed"
        aria-label={project ? "Project requests" : "Task work"}
      >
        <h3>
          <FormationLink kind={project ? "projects" : "tasks"} id={id}>
            {project ? "Project" : "Task"} {id}
          </FormationLink>
        </h3>
        <p>
          {formation.checking
            ? "Connecting to Formation…"
            : "Formation actions are unavailable."}
        </p>
        <ErrorNotice error={formation.error} retry={() => formation.retry()} />
      </section>
    );
  if (project)
    return (
      <ProjectRequests
        key={project}
        api={formation.api}
        instance={instance}
        projectId={project}
        files={files}
      />
    );
  return <TaskWork key={id} api={formation.api} id={id} files={files} />;
}
