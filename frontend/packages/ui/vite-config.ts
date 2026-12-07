import { createReadStream, existsSync } from "node:fs";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export function wingmanWeb(app: string) {
  return defineConfig({
    base: process.env.WINGMAN_WEB_BASE || "/",
    server: {
      host: process.env.WINGMAN_WEB_HOST || "127.0.0.1",
      allowedHosts: process.env.WINGMAN_WEB_ALLOWED_HOSTS?.split(","),
    },
    plugins: [
      react(),
      {
        name: "wingman-local-config",
        configureServer(server) {
          if (process.env.WINGMAN_LOCAL_WEB !== "1") return;
          const directory = resolve(import.meta.dirname, "../../../backend/config/local/web");
          server.middlewares.use((request, response, next) => {
            const path = request.url?.split("?", 1)[0];
            const config = path === "/config.js";
            if (!config && path !== "/wingman-ca.pem") return next();
            const file = config ? resolve(directory, app, "config.js") : resolve(directory, "wingman-ca.pem");
            if (!existsSync(file)) return next();

            response.setHeader("Cache-Control", "no-store");
            response.setHeader("Content-Type", config ? "text/javascript" : "application/x-pem-file");
            if (!config) {
              response.setHeader("Content-Disposition", 'attachment; filename="wingman-ca.pem"');
            }
            createReadStream(file).on("error", (error) => response.destroy(error)).pipe(response);
          });
        },
      },
    ],
  });
}
