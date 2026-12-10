import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The UI calls /api/...; Vite forwards it to the local FastAPI server, so the browser
// never needs CORS and nothing leaves 127.0.0.1.
const API_URL = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  // Served locally, not over the internet: one ~900 kB bundle is fine.
  build: { chunkSizeWarningLimit: 1500 },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": {
        target: API_URL,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
        // LLM answers can take a minute or two on this GPU.
        timeout: 15 * 60 * 1000,
        proxyTimeout: 15 * 60 * 1000,
      },
    },
  },
});
