import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = process.env.SILENTSIGNAL_BACKEND || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  build: {
    chunkSizeWarningLimit: 1500,
    modulePreload: { polyfill: false }, // else both pages share a chunk for it
    // two pages: the dashboard must stay "index" (the server finds its script as /assets/index-*.js)
    rollupOptions: { input: { index: "index.html", call: "call.html" } },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": backend,
      "/webhooks": backend,
      "/ws": { target: backend.replace("http", "ws"), ws: true },
    },
  },
});
