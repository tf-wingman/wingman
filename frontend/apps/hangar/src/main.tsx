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
import {
  Boxes,
  Network,
  Users,
  SlidersHorizontal,
  MessagesSquare,
} from "lucide-react";
import { CommanderPage, ServiceProvider, Shell } from "@wingman/ui";
import "@wingman/ui/style.css";
import { NodesPage } from "./nodes";
import { InstancesPage } from "./instances";
import { CatalogPage } from "./catalog";
import { ConversationsPage } from "./conversations";
import { TranscriptPage } from "./transcript";
import { HangarConfigPage } from "./config";

const router = createBrowserRouter(
  createRoutesFromElements(
    <Route
      element={
        <ServiceProvider service="hangar">
          <Shell
            title="Hangar"
            navigation={[
              {
                to: "/nodes",
                label: "Nodes",
                icon: <Network size={18} aria-hidden="true" />,
              },
              {
                to: "/instances",
                label: "Instances",
                icon: <Boxes size={18} aria-hidden="true" />,
              },
              {
                to: "/groups",
                label: "Groups",
                icon: <Users size={18} aria-hidden="true" />,
              },
              {
                to: "/harnesses",
                label: "Harnesses",
                icon: <SlidersHorizontal size={18} aria-hidden="true" />,
              },
              {
                to: "/conversations",
                label: "Conversations",
                icon: <MessagesSquare size={18} aria-hidden="true" />,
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
      <Route path="/nodes" element={<NodesPage />} />
      <Route path="/nodes/:id" element={<NodesPage />} />
      <Route path="/instances" element={<InstancesPage />} />
      <Route path="/instances/:id" element={<InstancesPage />} />
      <Route
        path="/groups"
        element={<CatalogPage key="groups" collection="groups" />}
      />
      <Route
        path="/groups/:id"
        element={<CatalogPage key="groups" collection="groups" />}
      />
      <Route
        path="/harnesses"
        element={<CatalogPage key="harnesses" collection="harnesses" />}
      />
      <Route
        path="/harnesses/:id"
        element={<CatalogPage key="harnesses" collection="harnesses" />}
      />
      <Route path="/config" element={<HangarConfigPage />} />
      <Route path="/conversations" element={<ConversationsPage />} />
      <Route path="/conversations/:id" element={<TranscriptPage />} />
      <Route
        path="/commander"
        element={
          <CommanderPage
            landing="/nodes"
            primaryCode="total_tokens_7d"
            dailyCode="total_tokens"
            dailyColumns={["input_tokens", "output_tokens", "total_tokens"]}
            labels={{
              agent_count: "Registered agents",
              reachable_node_count: "Reachable nodes",
              input_tokens_7d: "Input tokens · 7 days",
              output_tokens_7d: "Output tokens · 7 days",
              total_tokens_7d: "Reported tokens · 7 days",
              input_tokens: "Input tokens",
              output_tokens: "Output tokens",
              total_tokens: "Reported tokens",
            }}
          />
        }
      />
      <Route path="*" element={<Navigate to="/nodes" replace />} />
    </Route>,
  ),
  { basename: import.meta.env.BASE_URL },
);

createRoot(document.getElementById("root")!).render(
  <RouterProvider router={router} />,
);
