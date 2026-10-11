import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// When VITE_USE_MOCKS=false, API calls go to the Django backend on port 8000.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    // IPv4 loopback, like Django's runserver. Left as "localhost", Node on Windows listens on ::1 only,
    // and browsers that resolve localhost to 127.0.0.1 get "connection refused".
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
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
                  "Can't reach the backend on port 8000. Start it by running edutriage\\scripts\\start_dev.cmd " +
                  "(or, in edutriage\\backend: .venv\\Scripts\\python manage.py runserver).",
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
});
