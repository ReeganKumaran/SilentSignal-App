import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = process.env.SILENTSIGNAL_BACKEND || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1500 },
  server: {
    port: 5173,
    proxy: {
      "/api": backend,
      "/webhooks": backend,
      "/ws": { target: backend.replace("http", "ws"), ws: true },
    },
  },
});
