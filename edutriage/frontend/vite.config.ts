import path from "node:path";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// When VITE_USE_MOCKS=false, API calls go to the configured local Django backend.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backendPort = env.VITE_BACKEND_PORT || "8001";
  const frontendPort = Number(env.VITE_DEV_PORT || "5174");
  const backendTarget = `http://127.0.0.1:${backendPort}`;

  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: { "@": path.resolve(__dirname, "./src") },
    },
    server: {
      // IPv4 loopback, like Django's runserver. Left as "localhost", Node on Windows listens on ::1 only,
      // and browsers that resolve localhost to 127.0.0.1 get "connection refused".
      host: "127.0.0.1",
      port: frontendPort,
      strictPort: true,
      proxy: {
        "/api": {
          target: backendTarget,
          changeOrigin: true,
          // If Django isn't running, answer in the API's error format instead of a bare 500.
          configure: (proxy) => {
            proxy.on("error", (_err, _req, res) => {
              if (!("writeHead" in res) || res.headersSent) return;
              res.writeHead(503, { "Content-Type": "application/json" });
              res.end(
                JSON.stringify({
                  code: "backend_unreachable",
                  message:
                    `Can't reach the backend on port ${backendPort}. Start it by running ` +
                    "edutriage\\scripts\\start_dev.cmd (or, in edutriage\\backend: " +
                    ".venv\\Scripts\\python manage.py runserver 127.0.0.1:" +
                    `${backendPort}).`,
                }),
              );
            });
          },
        },
      },
    },
    build: {
      chunkSizeWarningLimit: 900,
    },
  };
});
