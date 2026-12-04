import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server on :5180 proxies the API to the FastAPI backend on :8765.
// In production the backend serves the built dist/ itself (gp-notes serve).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5180,
    strictPort: true,
    proxy: {
      "/api": "http://127.0.0.1:8765",
      "/healthz": "http://127.0.0.1:8765",
    },
  },
  build: {
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        manualChunks: { "ag-grid": ["ag-grid-community", "ag-grid-react"] },
      },
    },
  },
});
