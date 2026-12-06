import { createRoot } from "react-dom/client";
import {
  createBrowserRouter,
  createRoutesFromElements,
  Navigate,
  Outlet,
  Route,
  RouterProvider,
  ScrollRestoration,
} from "react-router-dom";
import { Columns3, FolderOpen, ChartNoAxesColumn } from "lucide-react";
import { CommanderPage, ConfigPage, ServiceProvider, Shell } from "@wingman/ui";
import "@wingman/ui/style.css";
import "./formation.css";
import { BoardPage } from "./board";
import { ProjectsPage } from "./projects";
import { TaskPage } from "./tasks";
import { ReportsPage } from "./reports";

const router = createBrowserRouter(
  createRoutesFromElements(
    <Route
      element={
        <ServiceProvider service="formation">
          <Shell
            title="Formation"
            navigation={[
              {
                to: "/board",
                label: "Board",
                icon: <Columns3 size={18} aria-hidden="true" />,
              },
              {
                to: "/projects",
                label: "Projects",
                icon: <FolderOpen size={18} aria-hidden="true" />,
              },
              {
                to: "/reports",
                label: "Reports",
                icon: <ChartNoAxesColumn size={18} aria-hidden="true" />,
              },
            ]}
          >
            <Outlet />
            <ScrollRestoration
              getKey={(location) => location.pathname + location.search}
            />
          </Shell>
        </ServiceProvider>
      }
    >
      <Route path="/board" element={<BoardPage />} />
      <Route path="/projects" element={<ProjectsPage />} />
      <Route path="/projects/:id" element={<ProjectsPage />} />
      <Route path="/tasks/:id" element={<TaskPage />} />
      <Route path="/reports" element={<ReportsPage />} />
      <Route path="/config" element={<ConfigPage />} />
      <Route
        path="/commander"
        element={
          <CommanderPage
            landing="/board"
            primaryCode="done_7d"
            dailyCode="done_count"
            labels={{
              project_count: "Projects",
              working_task_count: "Working tasks",
              done_7d: "Done · 7 days",
              done_count: "Done tasks",
            }}
          />
        }
      />
      <Route path="*" element={<Navigate to="/board" replace />} />
    </Route>,
  ),
  { basename: import.meta.env.BASE_URL },
);

createRoot(document.getElementById("root")!).render(
  <RouterProvider router={router} />,
);
