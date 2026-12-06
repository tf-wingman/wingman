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
import { FolderOpen } from "lucide-react";
import { CommanderPage, ConfigPage, ServiceProvider, Shell } from "@wingman/ui";
import "@wingman/ui/style.css";
import { FilesPage } from "./files";

const router = createBrowserRouter(
  createRoutesFromElements(
    <Route
      element={
        <ServiceProvider service="file_store">
          <Shell
            title="File Store"
            navigation={[
              {
                to: "/files",
                label: "Files",
                icon: <FolderOpen size={18} aria-hidden="true" />,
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
      <Route path="/files" element={<FilesPage />} />
      <Route path="/files/:hash" element={<FilesPage />} />
      <Route path="/config" element={<ConfigPage />} />
      <Route
        path="/commander"
        element={
          <CommanderPage
            landing="/files"
            labels={{
              object_count: "Distinct objects",
              logical_bytes: "Logical bytes",
              available_originals: "Available originals",
              new_objects: "New objects",
            }}
          />
        }
      />
      <Route path="*" element={<Navigate to="/files" replace />} />
    </Route>,
  ),
  { basename: import.meta.env.BASE_URL },
);

createRoot(document.getElementById("root")!).render(
  <RouterProvider router={router} />,
);
